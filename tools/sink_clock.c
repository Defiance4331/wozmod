/** sink_clock SECONDS CLOCK: record the musou_harness sink to stdout as 48 kHz stereo f32le, and write CLOCK, a JSON
    list of [graph cycle time in ns, first frame, frames] a buffer. Needs PipeWire 1.0.5, the first with
    pw_buffer.time. */
#include <inttypes.h>
#include <stdio.h>
#include <pipewire/pipewire.h>
#include <spa/param/audio/format-utils.h>

static struct pw_main_loop *loop;
static struct pw_stream *stream;
static uint64_t frames, target;
static FILE *clock_file;

static void process(void *unused)
{
    struct pw_buffer *b = pw_stream_dequeue_buffer(stream);
    if (!b)
        return;
    struct spa_data *d = b->buffer->datas;
    uint32_t bytes = d->chunk->size;
    if (bytes) {
        if (!b->time || !d->data || d->chunk->offset > d->maxsize ||
            bytes > d->maxsize - d->chunk->offset || bytes % 8 ||
            fwrite((char *)d->data + d->chunk->offset, 1, bytes, stdout) != bytes)
            exit(1);
        fprintf(clock_file, "%s[%" PRIu64 ",%" PRIu64 ",%u]", frames ? "," : "", b->time, frames, bytes / 8);
        frames += bytes / 8;
    }
    pw_stream_queue_buffer(stream, b);
    if (frames >= target)
        pw_main_loop_quit(loop);
}

int main(int argc, char **argv)
{
    if (argc != 3 || !(clock_file = fopen(argv[2], "w")))
        return 1;
    target = strtod(argv[1], NULL) * 48000;
    pw_init(NULL, NULL);
    loop = pw_main_loop_new(NULL);
    static const struct pw_stream_events events = { PW_VERSION_STREAM_EVENTS, .process = process };
    stream = pw_stream_new_simple(pw_main_loop_get_loop(loop), "wozmod monitor",
        pw_properties_new(PW_KEY_MEDIA_TYPE, "Audio", PW_KEY_MEDIA_CATEGORY, "Capture",
                          PW_KEY_TARGET_OBJECT, "musou_harness", PW_KEY_STREAM_CAPTURE_SINK, "true", NULL),
        &events, NULL);
    uint8_t buf[1024];
    struct spa_pod_builder builder = SPA_POD_BUILDER_INIT(buf, sizeof(buf));
    const struct spa_pod *format = spa_format_audio_raw_build(&builder, SPA_PARAM_EnumFormat,
        &SPA_AUDIO_INFO_RAW_INIT(.format = SPA_AUDIO_FORMAT_F32_LE, .rate = 48000, .channels = 2,
                                 .position = { SPA_AUDIO_CHANNEL_FL, SPA_AUDIO_CHANNEL_FR }));
    if (!stream || pw_stream_connect(stream, PW_DIRECTION_INPUT, PW_ID_ANY,
        PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS, &format, 1) < 0)
        return 1;
    fputs("[", clock_file);
    pw_main_loop_run(loop);
    fputs("]\n", clock_file);
    return frames < target || ferror(clock_file) || fclose(clock_file) || fflush(stdout);
}
