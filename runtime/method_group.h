/** Stage one object's method replacements together and restore the original method registry on failure. */
#ifndef WOZMOD_METHOD_GROUP_H
#define WOZMOD_METHOD_GROUP_H

#include "patch_group.h"
#include "device_hooks.h"

static SRWLOCK method_lock = SRWLOCK_INIT;
static struct {
    struct patch_group changes;
    struct hooks *registry;
    struct hooked_vtable *existing;
    struct hooked_vtable before;
    unsigned count;
    int failed;
} methods;

static void methods_begin(struct hooks *registry, void *object)
{
    AcquireSRWLockExclusive(&method_lock);
    methods.registry = registry;
    methods.count = registry->count;
    methods.existing = hook_vtable(registry, *(void ***)object);
    methods.failed = 0;
}

static int vtable_write(void **at, void *value)
{
    return patch_stage(&methods.changes, at, &value, sizeof value);
}

static void stage_method(void *object, u32 slot, void *fn)
{
    if (methods.failed || (slot < HOOK_SLOTS && (*(void ***)object)[slot] == fn))
        return;
    if (methods.existing && !methods.changes.first)
        methods.before = *methods.existing;
    if (!hook_put(methods.registry, object, slot, fn, vtable_write))
        methods.failed = 1;
}

static int methods_end(void)
{
    enum patch_result result = patch_finish(&methods.changes, !methods.failed);
    int ok = !methods.failed && result == PATCH_OK;
    if (!ok) {
        if (methods.existing)
            *methods.existing = methods.before;
        else if (methods.count < methods.registry->count) {
            methods.registry->count = methods.count;
            memset(&methods.registry->table[methods.count], 0, sizeof methods.before);
        }
    }
    ReleaseSRWLockExclusive(&method_lock);
    if (result == PATCH_UNSAFE)
        patch_emergency();
    return ok;
}

static int graphics_end(void)
{
    if (methods_end())
        return 1;
    incident_warning(WARNING_HOOK);
    note_text("refused: graphics method group");
    return 0;
}

static void hook_slot(void *object, u32 slot, void *fn)
{
    methods_begin(&hooks, object);
    stage_method(object, slot, fn);
    graphics_end();
}

#endif
