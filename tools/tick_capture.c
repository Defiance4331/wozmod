/** tick_capture WIDTH HEIGHT RATE RING SECONDS PIPELINE...: feed the test runtime's eight BGRx slots in the file RING
    to the pipeline's appsrc named input. A slot is FREE again only once GStreamer drops its last reference, so the
    writer must skip a busy one. Frames are stamped at RATE; av_sync.py puts the Present times in. */
#include <fcntl.h>
#include <stdio.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <gst/app/gstappsrc.h>

enum { SLOTS = 8, HEADER = 4096, READY = 16, FREE = 0, WRITTEN = 1, ENCODING = 2 };

static void release_slot(gpointer slot)
{
    g_atomic_int_set((gint *)slot, FREE);
}

int main(int argc, char **argv)
{
    gst_init(&argc, &argv);
    if (argc < 7)
        return 1;
    int w = atoi(argv[1]), h = atoi(argv[2]), rate = atoi(argv[3]);
    double seconds = g_ascii_strtod(argv[5], NULL);
    if (w <= 0 || w > 1920 || h <= 0 || h > 1080 || rate <= 60 || !(seconds > 0 && seconds <= 600))
        return 1;
    size_t size = w * h * 4, bytes = HEADER + SLOTS * size;
    int fd = open(argv[4], O_RDWR | O_NOFOLLOW);
    struct stat info;
    if (fd < 0 || fstat(fd, &info) || info.st_size != (off_t)bytes)
        return 1;
    gint *ring = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (ring == MAP_FAILED)
        return 1;

    GError *error = NULL;
    GstElement *pipeline = gst_parse_launchv((const gchar **)&argv[6], &error);
    if (error) {
        fprintf(stderr, "%s\n", error->message);
        return 1;
    }
    GstAppSrc *source = GST_APP_SRC(gst_bin_get_by_name(GST_BIN(pipeline), "input"));
    GstBus *bus = gst_element_get_bus(pipeline);
    if (!source || gst_element_set_state(pipeline, GST_STATE_PLAYING) == GST_STATE_CHANGE_FAILURE)
        return 1;
    guint frames = 0;
    gint64 end = g_get_monotonic_time() + seconds * G_USEC_PER_SEC;
    g_atomic_int_set(ring + READY, 1);
    while (g_get_monotonic_time() < end) {
        guint slot = frames % SLOTS;
        if (!g_atomic_int_compare_and_exchange(ring + slot, WRITTEN, ENCODING)) {
            g_usleep(200);
            continue;
        }
        guint8 *data = (guint8 *)ring + HEADER + slot * size;
        GstBuffer *frame = gst_buffer_new_wrapped_full(GST_MEMORY_FLAG_READONLY, data, size, 0, size,
                                                        ring + slot, release_slot);
        GST_BUFFER_PTS(frame) = gst_util_uint64_scale(frames, GST_SECOND, rate);
        if (gst_app_src_push_buffer(source, frame) != GST_FLOW_OK)
            break;
        frames++;
    }
    g_atomic_int_set(ring + READY, 0);
    fprintf(stderr, "received %u\n", frames);
    gst_app_src_end_of_stream(source);
    GstMessage *message = gst_bus_timed_pop_filtered(bus, 5 * GST_SECOND, GST_MESSAGE_ERROR | GST_MESSAGE_EOS);
    if (message && GST_MESSAGE_TYPE(message) == GST_MESSAGE_ERROR) {
        gst_message_parse_error(message, &error, NULL);
        fprintf(stderr, "%s\n", error->message);
    }
    gst_element_set_state(pipeline, GST_STATE_NULL);
    return !message || error || !frames;
}
