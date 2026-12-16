/*
 * Single-clip in-memory donor voice transcoder: RIFF WAVE (XMA1, XMA2, ATRAC3plus, PCM)
 * -> 48 kHz mono Ogg Vorbis using pinned libavformat/libavcodec/libswresample + libvorbis/libogg.
 *
 * Threading, batching, and KOVS wrapping live in native/src/lib.rs (wozmod_native).
 * Each call to wozmod_voice_transcode holds no shared mutable state and is safe to run
 * concurrently across worker threads.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <ogg/ogg.h>
#include <vorbis/codec.h>
#include <vorbis/vorbisenc.h>

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libavutil/log.h>
#include <libswresample/swresample.h>

#ifdef _WIN32
#define WOZMOD_EXPORT __declspec(dllexport)
#else
#define WOZMOD_EXPORT __attribute__((visibility("default")))
#endif

typedef struct {
    uint8_t *data;
    size_t len;
    size_t cap;
} Buf;

static int buf_append(Buf *b, const void *src, size_t n) {
    if (n == 0)
        return 0;
    if (b->len + n > b->cap) {
        size_t ncap = b->cap ? b->cap * 2 : 65536;
        while (ncap < b->len + n)
            ncap *= 2;
        uint8_t *p = realloc(b->data, ncap);
        if (!p)
            return -1;
        b->data = p;
        b->cap = ncap;
    }
    memcpy(b->data + b->len, src, n);
    b->len += n;
    return 0;
}

typedef struct {
    const uint8_t *data;
    size_t len;
    size_t pos;
} MemReader;

static int mem_read(void *opaque, uint8_t *buf, int buf_size) {
    MemReader *mr = opaque;
    size_t rem = mr->len - mr->pos;
    if (rem == 0)
        return AVERROR_EOF;
    size_t n = (size_t)buf_size < rem ? (size_t)buf_size : rem;
    memcpy(buf, mr->data + mr->pos, n);
    mr->pos += n;
    return (int)n;
}

static int64_t mem_seek(void *opaque, int64_t offset, int whence) {
    MemReader *mr = opaque;
    if (whence == AVSEEK_SIZE)
        return (int64_t)mr->len;
    int64_t npos = 0;
    if (whence == SEEK_SET)
        npos = offset;
    else if (whence == SEEK_CUR)
        npos = (int64_t)mr->pos + offset;
    else if (whence == SEEK_END)
        npos = (int64_t)mr->len + offset;
    else
        return AVERROR(EINVAL);
    if (npos < 0 || (size_t)npos > mr->len)
        return AVERROR(EINVAL);
    mr->pos = (size_t)npos;
    return npos;
}

static int emit_ogg_pages(ogg_stream_state *os, Buf *out, int flush) {
    ogg_page og;
    if (flush) {
        while (ogg_stream_flush(os, &og) != 0) {
            if (buf_append(out, og.header, (size_t)og.header_len) < 0)
                return -1;
            if (buf_append(out, og.body, (size_t)og.body_len) < 0)
                return -1;
        }
    } else {
        while (ogg_stream_pageout_fill(os, &og, 65025) != 0) {
            if (buf_append(out, og.header, (size_t)og.header_len) < 0)
                return -1;
            if (buf_append(out, og.body, (size_t)og.body_len) < 0)
                return -1;
        }
    }
    return 0;
}

static int handle_frame(const AVFrame *frame, const AVCodecContext *dec_ctx, SwrContext *swr,
                        int need_swr, int32_t trim_start, int32_t trim_end,
                        int64_t *decoded_in_samples, Buf *raw_mono,
                        float **tmp_buf, size_t *tmp_cap) {
    int s0 = 0;
    int s1 = frame->nb_samples;
    if (trim_start >= 0) {
        if (*decoded_in_samples + s1 <= trim_start) {
            *decoded_in_samples += frame->nb_samples;
            return 0;
        }
        if (*decoded_in_samples < trim_start)
            s0 = (int)(trim_start - *decoded_in_samples);
        if (trim_end >= 0) {
            if (*decoded_in_samples >= trim_end) {
                *decoded_in_samples += frame->nb_samples;
                return 0;
            }
            if (*decoded_in_samples + s1 > trim_end)
                s1 = (int)(trim_end - *decoded_in_samples);
        }
    }
    *decoded_in_samples += frame->nb_samples;
    int keep = s1 - s0;
    if (keep <= 0)
        return 0;

    if (!need_swr)
        return buf_append(raw_mono, (const float *)frame->data[0] + s0, (size_t)keep * sizeof(float));

    int in_ch = dec_ctx->ch_layout.nb_channels;
    if (in_ch < 1 || in_ch > 2)
        return -1;
    int out_max = swr_get_out_samples(swr, keep) + 64;
    if ((size_t)out_max > *tmp_cap) {
        float *p = realloc(*tmp_buf, (size_t)out_max * sizeof(float));
        if (!p)
            return -1;
        *tmp_buf = p;
        *tmp_cap = (size_t)out_max;
    }
    uint8_t *out_planes[1] = { (uint8_t *)(*tmp_buf) };
    const uint8_t *in_planes[2] = { NULL, NULL };
    if (av_sample_fmt_is_planar(dec_ctx->sample_fmt)) {
        int bps = av_get_bytes_per_sample(dec_ctx->sample_fmt);
        for (int c = 0; c < in_ch; c++)
            in_planes[c] = frame->data[c] + (size_t)s0 * (size_t)bps;
    } else {
        int bps = av_get_bytes_per_sample(dec_ctx->sample_fmt) * in_ch;
        in_planes[0] = frame->data[0] + (size_t)s0 * (size_t)bps;
    }
    int got = swr_convert(swr, out_planes, out_max, in_planes, keep);
    if (got < 0)
        return -1;
    if (got > 0)
        return buf_append(raw_mono, *tmp_buf, (size_t)got * sizeof(float));
    return 0;
}

WOZMOD_EXPORT int wozmod_voice_abi(void) {
    return 1;
}

WOZMOD_EXPORT void wozmod_voice_init(void) {
    av_log_set_level(AV_LOG_QUIET);
}

WOZMOD_EXPORT void wozmod_voice_free(uint8_t *ptr) {
    free(ptr);
}

/*
 * Transcode one RIFF WAVE clip in memory to 48 kHz mono Ogg Vorbis (serial 0).
 * trim_start / trim_end: optional [start, end) sample range at the input rate (-1 for unset).
 * quality: libvorbis VBR quality (e.g. 0.7f for -q:a 7).
 * Returns 0 on success (caller frees *out_ptr via wozmod_voice_free), negative on failure.
 */
WOZMOD_EXPORT int wozmod_voice_transcode(const uint8_t *riff, size_t riff_len,
                                         int32_t trim_start, int32_t trim_end,
                                         float quality,
                                         uint8_t **out_ptr, size_t *out_len) {
    int rc = -1;
    AVIOContext *avio = NULL;
    AVFormatContext *fmt = NULL;
    AVCodecContext *dec_ctx = NULL;
    SwrContext *swr = NULL;
    AVPacket *pkt = NULL;
    AVFrame *frame = NULL;
    Buf raw_mono = { 0, 0, 0 };
    Buf out = { 0, 0, 0 };
    float *tmp_buf = NULL;
    size_t tmp_cap = 0;

    if (!riff || riff_len == 0 || !out_ptr || !out_len)
        return -2;
    *out_ptr = NULL;
    *out_len = 0;

    MemReader mr = { riff, riff_len, 0 };
    uint8_t *avio_buf = av_malloc(32768);
    if (!avio_buf)
        goto cleanup;
    avio = avio_alloc_context(avio_buf, 32768, 0, &mr, mem_read, NULL, mem_seek);
    if (!avio) {
        av_free(avio_buf);
        goto cleanup;
    }
    fmt = avformat_alloc_context();
    if (!fmt)
        goto cleanup;
    fmt->pb = avio;
    fmt->flags |= AVFMT_FLAG_CUSTOM_IO;

    const AVInputFormat *wav_fmt = av_find_input_format("wav");
    if (!wav_fmt)
        goto cleanup;
    if (avformat_open_input(&fmt, NULL, wav_fmt, NULL) < 0)
        goto cleanup;
    if (avformat_find_stream_info(fmt, NULL) < 0)
        goto cleanup;
    if (fmt->nb_streams < 1)
        goto cleanup;

    AVStream *st = fmt->streams[0];
    const AVCodec *dec = avcodec_find_decoder(st->codecpar->codec_id);
    if (!dec)
        goto cleanup;
    dec_ctx = avcodec_alloc_context3(dec);
    if (!dec_ctx)
        goto cleanup;
    if (avcodec_parameters_to_context(dec_ctx, st->codecpar) < 0)
        goto cleanup;
    dec_ctx->thread_count = 1;
    if (avcodec_open2(dec_ctx, dec, NULL) < 0)
        goto cleanup;

    int in_ch = dec_ctx->ch_layout.nb_channels;
    int in_rate = dec_ctx->sample_rate;
    if (in_ch < 1 || in_ch > 2 || in_rate <= 0)
        goto cleanup;
    int need_swr = (in_rate != 48000 || in_ch != 1 || dec_ctx->sample_fmt != AV_SAMPLE_FMT_FLTP);
    if (need_swr) {
        AVChannelLayout out_layout = AV_CHANNEL_LAYOUT_MONO;
        if (swr_alloc_set_opts2(&swr, &out_layout, AV_SAMPLE_FMT_FLT, 48000,
                                &dec_ctx->ch_layout, dec_ctx->sample_fmt, in_rate, 0, NULL) < 0)
            goto cleanup;
        if (in_ch == 2) {
            double matrix[2] = { 0.5, 0.5 };
            if (swr_set_matrix(swr, matrix, 2) < 0)
                goto cleanup;
        }
        if (swr_init(swr) < 0)
            goto cleanup;
    }

    pkt = av_packet_alloc();
    frame = av_frame_alloc();
    if (!pkt || !frame)
        goto cleanup;

    int64_t decoded_in_samples = 0;
    while (av_read_frame(fmt, pkt) >= 0) {
        if (pkt->stream_index == 0 && avcodec_send_packet(dec_ctx, pkt) >= 0) {
            while (avcodec_receive_frame(dec_ctx, frame) >= 0) {
                if (handle_frame(frame, dec_ctx, swr, need_swr, trim_start, trim_end,
                                 &decoded_in_samples, &raw_mono, &tmp_buf, &tmp_cap) < 0) {
                    av_packet_unref(pkt);
                    goto cleanup;
                }
            }
        }
        av_packet_unref(pkt);
    }
    avcodec_send_packet(dec_ctx, NULL);
    while (avcodec_receive_frame(dec_ctx, frame) >= 0) {
        if (handle_frame(frame, dec_ctx, swr, need_swr, trim_start, trim_end,
                         &decoded_in_samples, &raw_mono, &tmp_buf, &tmp_cap) < 0)
            goto cleanup;
    }
    if (swr) {
        int out_max = swr_get_out_samples(swr, 0) + 64;
        if ((size_t)out_max > tmp_cap) {
            float *p = realloc(tmp_buf, (size_t)out_max * sizeof(float));
            if (!p)
                goto cleanup;
            tmp_buf = p;
            tmp_cap = (size_t)out_max;
        }
        uint8_t *out_planes[1] = { (uint8_t *)tmp_buf };
        int got = swr_convert(swr, out_planes, out_max, NULL, 0);
        if (got < 0)
            goto cleanup;
        if (got > 0 && buf_append(&raw_mono, tmp_buf, (size_t)got * sizeof(float)) < 0)
            goto cleanup;
    }

    const float *pcm = (const float *)raw_mono.data;
    size_t nsamples = raw_mono.len / sizeof(float);

    vorbis_info vi;
    vorbis_info_init(&vi);
    if (vorbis_encode_init_vbr(&vi, 1, 48000, quality) != 0) {
        vorbis_info_clear(&vi);
        goto cleanup;
    }
    vorbis_comment vc;
    vorbis_comment_init(&vc);
    vorbis_dsp_state vd;
    vorbis_block vb;
    if (vorbis_analysis_init(&vd, &vi) != 0) {
        vorbis_comment_clear(&vc);
        vorbis_info_clear(&vi);
        goto cleanup;
    }
    if (vorbis_block_init(&vd, &vb) != 0) {
        vorbis_dsp_clear(&vd);
        vorbis_comment_clear(&vc);
        vorbis_info_clear(&vi);
        goto cleanup;
    }

    ogg_stream_state os;
    ogg_stream_init(&os, 0);

    ogg_packet hdr, hdr_comm, hdr_code;
    vorbis_analysis_headerout(&vd, &vc, &hdr, &hdr_comm, &hdr_code);
    ogg_stream_packetin(&os, &hdr);
    ogg_stream_packetin(&os, &hdr_comm);
    ogg_stream_packetin(&os, &hdr_code);
    if (emit_ogg_pages(&os, &out, 1) < 0)
        goto vorbis_cleanup;

    size_t pos = 0;
    const size_t step = 64;
    while (pos < nsamples) {
        size_t n = nsamples - pos;
        if (n > step)
            n = step;
        float **buffer = vorbis_analysis_buffer(&vd, (int)n);
        memcpy(buffer[0], pcm + pos, n * sizeof(float));
        vorbis_analysis_wrote(&vd, (int)n);
        pos += n;

        while (vorbis_analysis_blockout(&vd, &vb) == 1) {
            vorbis_analysis(&vb, NULL);
            vorbis_bitrate_addblock(&vb);
            ogg_packet op;
            while (vorbis_bitrate_flushpacket(&vd, &op)) {
                ogg_stream_packetin(&os, &op);
                if (emit_ogg_pages(&os, &out, 0) < 0)
                    goto vorbis_cleanup;
            }
        }
    }

    vorbis_analysis_wrote(&vd, 0);
    while (vorbis_analysis_blockout(&vd, &vb) == 1) {
        vorbis_analysis(&vb, NULL);
        vorbis_bitrate_addblock(&vb);
        ogg_packet op;
        while (vorbis_bitrate_flushpacket(&vd, &op)) {
            ogg_stream_packetin(&os, &op);
            if (emit_ogg_pages(&os, &out, 0) < 0)
                goto vorbis_cleanup;
        }
    }
    if (emit_ogg_pages(&os, &out, 1) < 0)
        goto vorbis_cleanup;

    *out_ptr = out.data;
    *out_len = out.len;
    out.data = NULL;
    rc = 0;

vorbis_cleanup:
    ogg_stream_clear(&os);
    vorbis_block_clear(&vb);
    vorbis_dsp_clear(&vd);
    vorbis_comment_clear(&vc);
    vorbis_info_clear(&vi);

cleanup:
    free(out.data);
    free(raw_mono.data);
    free(tmp_buf);
    av_frame_free(&frame);
    av_packet_free(&pkt);
    swr_free(&swr);
    avcodec_free_context(&dec_ctx);
    if (fmt)
        avformat_close_input(&fmt);
    if (avio) {
        av_freep(&avio->buffer);
        avio_context_free(&avio);
    }
    return rc;
}
