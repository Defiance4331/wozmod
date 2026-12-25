#ifndef WOZMOD_LOG_QUEUE_H
#define WOZMOD_LOG_QUEUE_H

#include <string.h>
#include <windows.h>

/** Lines on their way to a log file. Threads that must not wait for the disk add them, and a thread of the queue's own
    writes them every LOG_QUEUE_MS, in the order they were added. */
/* A write to a file waits while the system saves the same page to the disk:
   https://github.com/torvalds/linux/blob/v6.12/mm/page-writeback.c#L3220 */
#define LOG_QUEUE_BYTES 0x40000
#define LOG_QUEUE_MS 50
static struct {
    SRWLOCK adding, writing;
    unsigned half, used, lost, started;
    char text[2][LOG_QUEUE_BYTES];
} log_queue;

/** Writes the lines added so far to file. Never waits for another thread: when one is in the way, the lines stay. Call
    it at the process's end too, where the queue's thread is gone and may have kept a lock. */
static void log_queue_write(HANDLE file)
{
    unsigned used, lost, half;
    char note[48];
    DWORD written;
    if (!TryAcquireSRWLockExclusive(&log_queue.writing))
        return;
    if (TryAcquireSRWLockExclusive(&log_queue.adding)) {
        half = log_queue.half, used = log_queue.used, lost = log_queue.lost;
        log_queue.half = !half, log_queue.used = log_queue.lost = 0;
        ReleaseSRWLockExclusive(&log_queue.adding);
        if (used)
            WriteFile(file, log_queue.text[half], used, &written, 0);
        if (lost)
            WriteFile(file, note, wsprintfA(note, "log lines lost: %u\r\n", lost), &written, 0);
    }
    ReleaseSRWLockExclusive(&log_queue.writing);
}

static DWORD WINAPI log_queue_thread(void *file)
{
    for (;;) {
        Sleep(LOG_QUEUE_MS);
        log_queue_write(file);
    }
    return 0;
}

/** Adds one whole line for file, which every call must name alike. A line that finds the queue full is counted as lost
    in the log. */
static void log_queue_add(HANDLE file, const char *line, unsigned length)
{
    HANDLE thread;
    if (!InterlockedExchange((LONG *)&log_queue.started, 1) && (thread = CreateThread(0, 0, log_queue_thread, file, 0, 0)))
        CloseHandle(thread);
    AcquireSRWLockExclusive(&log_queue.adding);
    if (length <= LOG_QUEUE_BYTES - log_queue.used) {
        memcpy(log_queue.text[log_queue.half] + log_queue.used, line, length);
        log_queue.used += length;
    } else
        log_queue.lost++;
    ReleaseSRWLockExclusive(&log_queue.adding);
}

#endif
