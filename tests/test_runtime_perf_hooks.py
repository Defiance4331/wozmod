"""Synthetic and stock-differential tests for runtime/const_cache.h, runtime/early_z.h, and runtime/pose_parallel.h."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

import pytest

from wozmod.formats import pe
from wozmod.runtime import english_runtime as layout

SYNTHETIC_CACHE_EZ = r'''
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

enum {
    DEVICE_CREATE_TEXTURE = 23,
    DEVICE_CREATE_VERTEX_BUFFER = 26,
    DEVICE_UPDATE_TEXTURE = 31,
    DEVICE_SET_TEXTURE = 65,
    DEVICE_SET_VERTEX_SHADER_CONSTANT_F = 94,
    DEVICE_SET_PIXEL_SHADER_CONSTANT_F = 109,
};

#include "device_hooks.h"
static struct hooks hooks;
#define patch_emergency() ExitProcess(50)
#define incident_warning(code) ExitProcess(51)
#define note_text(s) ((void)0)
#include "method_group.h"
#define REAL(type, object, slot) ((type)hook_real(&hooks, object, slot))

#include "const_cache.h"
#include "early_z.h"

static int fail_count;
#define CHECK(cond, msg) do { if (!(cond)) { printf("FAIL: %s\n", msg); fail_count++; } } while (0)

static u32 log_rs_calls, log_vs_calls, log_ps_calls, log_dip_calls, log_tex_calls, log_sb_apply, log_addref;
static u32 last_vs_starts[16], last_vs_counts[16], last_vs_n;
static u32 last_rs_state[32], last_rs_val[32], last_rs_n;
static u32 hw_rs[EZ_RS_MAX];
static float gpu_vs[256][4];
static float gpu_ps[224][4];
static void *gpu_tex[17];
static void *gpu_ps_obj;

static u32 __stdcall m_addref(void *o) { (void)o; return ++log_addref; }
static long __stdcall m_sb_capture(void *sb) { (void)sb; return 0; }
static long __stdcall m_sb_apply(void *sb) { (void)sb; log_sb_apply++; return 0; }
static void *sb_vt[8] = {NULL, NULL, NULL, NULL, (void *)m_sb_capture, (void *)m_sb_apply, NULL, NULL};
static void *sb_obj = sb_vt;

static long __stdcall m_create_tex(void *d, u32 w, u32 h, u32 lv, u32 us, u32 fmt, u32 pl, void **out, void *sh) {
    (void)d; (void)w; (void)h; (void)lv; (void)us; (void)fmt; (void)pl; (void)sh; *out = NULL; return 0;
}
static long __stdcall m_create_cube(void *d, u32 e, u32 lv, u32 us, u32 fmt, u32 pl, void **out, void *sh) {
    (void)d; (void)e; (void)lv; (void)us; (void)fmt; (void)pl; (void)sh; *out = NULL; return 0;
}
static long __stdcall m_create_vol(void *d, u32 w, u32 h, u32 dp, u32 lv, u32 us, u32 fmt, u32 pl, void **out, void *sh) {
    (void)d; (void)w; (void)h; (void)dp; (void)lv; (void)us; (void)fmt; (void)pl; (void)sh; *out = NULL; return 0;
}
static long __stdcall m_create_vb(void *d, u32 l, u32 u, u32 f, u32 p, void **o, void *s) {
    (void)d; (void)l; (void)u; (void)f; (void)p; (void)s; *o = NULL; return 0;
}
static long __stdcall m_create_ib(void *d, u32 l, u32 u, u32 f, u32 p, void **o, void *s) {
    (void)d; (void)l; (void)u; (void)f; (void)p; (void)s; *o = NULL; return 0;
}
static long __stdcall m_update_tex(void *d, void *a, void *b) { (void)d; (void)a; (void)b; return 0; }
static long __stdcall m_clear(void *d, u32 a, const void *b, u32 c, u32 e, float z, u32 s) {
    (void)d; (void)a; (void)b; (void)c; (void)e; (void)z; (void)s; return 0;
}
static long __stdcall m_set_rs(void *d, u32 st, u32 v) {
    (void)d;
    log_rs_calls++;
    if (st < EZ_RS_MAX) hw_rs[st] = v;
    if (last_rs_n < 32) last_rs_state[last_rs_n] = st, last_rs_val[last_rs_n] = v, last_rs_n++;
    return 0;
}
static long __stdcall m_get_rs(void *d, u32 st, u32 *out) {
    (void)d;
    *out = st < EZ_RS_MAX ? hw_rs[st] : 0;
    return 0;
}
static long __stdcall m_create_sb(void *d, u32 type, void **out) { (void)d; (void)type; *out = &sb_obj; return 0; }
static long __stdcall m_begin_sb(void *d) { (void)d; return 0; }
static long __stdcall m_end_sb(void *d, void **out) { (void)d; *out = &sb_obj; return 0; }
static long __stdcall m_set_tex(void *d, u32 st, void *t) {
    (void)d;
    log_tex_calls++;
    if (st < 16) gpu_tex[st] = t;
    return 0;
}
static long __stdcall m_set_samp(void *d, u32 a, u32 b, u32 c) { (void)d; (void)a; (void)b; (void)c; return 0; }
static long __stdcall m_dp(void *d, u32 a, u32 b, u32 c) { (void)d; (void)a; (void)b; (void)c; return 0; }
static long __stdcall m_dip(void *d, u32 t, int b, u32 f, u32 c, u32 s, u32 p) {
    (void)d; (void)t; (void)b; (void)f; (void)c; (void)s; (void)p;
    log_dip_calls++;
    return 0;
}
static long __stdcall m_dpup(void *d, u32 a, u32 b, const void *c, u32 e) { (void)d; (void)a; (void)b; (void)c; (void)e; return 0; }
static long __stdcall m_dipup(void *d, u32 a, u32 b, u32 c, u32 e, const void *f, u32 g, const void *h, u32 i) {
    (void)d; (void)a; (void)b; (void)c; (void)e; (void)f; (void)g; (void)h; (void)i; return 0;
}
static long __stdcall m_create_obj(void *d, const void *p, void **o) { (void)d; (void)p; *o = NULL; return 0; }
static long __stdcall m_set_obj(void *d, void *o) { (void)d; (void)o; return 0; }
static long __stdcall m_set_ps_obj(void *d, void *o) { (void)d; gpu_ps_obj = o; return 0; }
static long __stdcall m_get_ps_obj(void *d, void **o) { (void)d; *o = gpu_ps_obj; return 0; }
static long __stdcall m_set_fvf(void *d, u32 f) { (void)d; (void)f; return 0; }
static long __stdcall m_set_vs_f(void *d, u32 start, const float *data, u32 count) {
    (void)d;
    log_vs_calls++;
    if (last_vs_n < 16) last_vs_starts[last_vs_n] = start, last_vs_counts[last_vs_n] = count, last_vs_n++;
    memcpy(gpu_vs + start, data, count * 16);
    return 0;
}
static long __stdcall m_get_vs_f(void *d, u32 start, float *data, u32 count) {
    (void)d;
    memcpy(data, gpu_vs + start, count * 16);
    return 0;
}
static long __stdcall m_set_vs_i(void *d, u32 a, const int *b, u32 c) { (void)d; (void)a; (void)b; (void)c; return 0; }
static long __stdcall m_set_stream(void *d, u32 a, void *b, u32 c, u32 e) { (void)d; (void)a; (void)b; (void)c; (void)e; return 0; }
static long __stdcall m_set_sfreq(void *d, u32 a, u32 b) { (void)d; (void)a; (void)b; return 0; }
static long __stdcall m_set_ib(void *d, void *a) { (void)d; (void)a; return 0; }
static long __stdcall m_set_ps_f(void *d, u32 start, const float *data, u32 count) {
    (void)d;
    log_ps_calls++;
    memcpy(gpu_ps + start, data, count * 16);
    return 0;
}
static long __stdcall m_get_ps_f(void *d, u32 start, float *data, u32 count) {
    (void)d;
    memcpy(data, gpu_ps + start, count * 16);
    return 0;
}

static void test_mip_opacity(void)
{
    u8 dxt1_op[8] = {0xff, 0xff, 0x00, 0x00, 0xff, 0xff, 0xff, 0xff};
    CHECK(ez_mip_is_opaque(0x31545844u, dxt1_op, 8, 4, 4) == 1, "DXT1 c0>c1 opaque");
    u8 dxt1_tr[8] = {0x00, 0x00, 0xff, 0xff, 0x00, 0x00, 0x00, 0xc0};
    CHECK(ez_mip_is_opaque(0x31545844u, dxt1_tr, 8, 4, 4) == 0, "DXT1 c0<=c1 idx3 transparent");
    u8 dxt1_no3[8] = {0x00, 0x00, 0xff, 0xff, 0xaa, 0x55, 0x00, 0xaa};
    CHECK(ez_mip_is_opaque(0x31545844u, dxt1_no3, 8, 4, 4) == 1, "DXT1 c0<=c1 no idx3 opaque");

    u8 dxt3[16];
    memset(dxt3, 0xff, sizeof dxt3);
    CHECK(ez_mip_is_opaque(0x33545844u, dxt3, 16, 4, 4) == 1, "DXT3 all 0xF opaque");
    dxt3[7] = 0xef;
    CHECK(ez_mip_is_opaque(0x33545844u, dxt3, 16, 4, 4) == 0, "DXT3 single 0xE transparent");

    u8 dxt5[16];
    memset(dxt5, 0, sizeof dxt5);
    dxt5[0] = 255, dxt5[1] = 255;
    CHECK(ez_mip_is_opaque(0x35545844u, dxt5, 16, 4, 4) == 1, "DXT5 a0=a1=255 all idx0 opaque");
    dxt5[2] = 6;
    CHECK(ez_mip_is_opaque(0x35545844u, dxt5, 16, 4, 4) == 0, "DXT5 a0=a1=255 idx6 transparent");
    dxt5[2] = 7;
    CHECK(ez_mip_is_opaque(0x35545844u, dxt5, 16, 4, 4) == 1, "DXT5 a0=a1=255 idx7 opaque");
    dxt5[0] = 255, dxt5[1] = 254, dxt5[2] = 1;
    CHECK(ez_mip_is_opaque(0x35545844u, dxt5, 16, 4, 4) == 0, "DXT5 a0>a1 idx1=254 transparent");

    u32 argb[2] = {0xff112233u, 0xff445566u};
    CHECK(ez_mip_is_opaque(21u, (const u8 *)argb, 8, 2, 1) == 1, "A8R8G8B8 opaque");
    argb[1] = 0xfe445566u;
    CHECK(ez_mip_is_opaque(21u, (const u8 *)argb, 8, 2, 1) == 0, "A8R8G8B8 0xFE transparent");
    u16 a1555 = 0x8000u;
    CHECK(ez_mip_is_opaque(25u, (const u8 *)&a1555, 2, 1, 1) == 1, "A1R5G5B5 opaque 1x1");
    a1555 = 0x7fffu;
    CHECK(ez_mip_is_opaque(25u, (const u8 *)&a1555, 2, 1, 1) == 0, "A1R5G5B5 transparent 1x1");
    u16 a4444 = 0xf000u;
    CHECK(ez_mip_is_opaque(26u, (const u8 *)&a4444, 2, 1, 1) == 1, "A4R4G4B4 opaque 1x1");
    a4444 = 0xefffu;
    CHECK(ez_mip_is_opaque(26u, (const u8 *)&a4444, 2, 1, 1) == 0, "A4R4G4B4 transparent 1x1");
}

static void test_vb_and_shader_parsers(void)
{
    u8 vb[36 * 3];
    memset(vb, 0, sizeof vb);
    for (int i = 0; i < 3; i++) vb[i * 36 + 24 + 3] = 0xff;
    CHECK((ez_scan_vb_color0(vb, sizeof vb) & 1) == 1, "VB stride 36 opaque");
    vb[2 * 36 + 24 + 3] = 0xfe;
    CHECK((ez_scan_vb_color0(vb, sizeof vb) & 1) == 0, "VB stride 36 single 0xFE alpha");

    u32 sh[] = {
        0xffff0300u,
        0x0002fffeu, 0x0000ffffu, 0x12345678u,
        0x01000041u, 0x800f0000u,
        0x02000001u, 0x800f0800u, 0x90e40000u,
        0x0000ffffu,
    };
    u32 dwords = 0;
    u32 h = ez_hash_shader(sh, &dwords);
    CHECK(h != 0 && dwords == 10, "ez_hash_shader skips comment payload with 0x0000FFFF");
    u32 out[16];
    u32 nw = ez_strip_texkill(sh, dwords, out, 16);
    CHECK(nw == 8 && out[4] == 0x02000001u && out[7] == 0x0000ffffu, "ez_strip_texkill removes only 0x0041");
}

static void test_const_cache_and_lazy_rs(void)
{
    void *vt[120];
    memset(vt, 0, sizeof vt);
    vt[23] = (void *)m_create_tex;
    vt[24] = (void *)m_create_cube;
    vt[25] = (void *)m_create_vol;
    vt[26] = (void *)m_create_vb;
    vt[27] = (void *)m_create_ib;
    vt[31] = (void *)m_update_tex;
    vt[43] = (void *)m_clear;
    vt[57] = (void *)m_set_rs;
    vt[58] = (void *)m_get_rs;
    vt[59] = (void *)m_create_sb;
    vt[60] = (void *)m_begin_sb;
    vt[61] = (void *)m_end_sb;
    vt[65] = (void *)m_set_tex;
    vt[69] = (void *)m_set_samp;
    vt[81] = (void *)m_dp;
    vt[82] = (void *)m_dip;
    vt[83] = (void *)m_dpup;
    vt[84] = (void *)m_dipup;
    vt[86] = (void *)m_create_obj;
    vt[87] = (void *)m_set_obj;
    vt[89] = (void *)m_set_fvf;
    vt[91] = (void *)m_create_obj;
    vt[92] = (void *)m_set_obj;
    vt[94] = (void *)m_set_vs_f;
    vt[95] = (void *)m_get_vs_f;
    vt[96] = (void *)m_set_vs_i;
    vt[100] = (void *)m_set_stream;
    vt[102] = (void *)m_set_sfreq;
    vt[104] = (void *)m_set_ib;
    vt[106] = (void *)m_create_obj;
    vt[107] = (void *)m_set_ps_obj;
    vt[108] = (void *)m_get_ps_obj;
    vt[109] = (void *)m_set_ps_f;
    vt[110] = (void *)m_get_ps_f;

    void *dev_obj = vt;
    void *dev = &dev_obj;
    methods_begin(&hooks, dev);
    stage_method(dev, 24, (void *)cached_create_cube);
    stage_method(dev, HOOK_SLOTS, (void *)cached_create_vol);
    CHECK(!methods_end() && !hooks.count && vt[24] == (void *)m_create_cube,
          "invalid second slot left a partial vtable or registered an unhooked device");
    methods_begin(&hooks, dev);
    const_cache_hook_device(dev);
    ez_hook_device(dev);
    CHECK(graphics_end(), "device methods failed to commit");
    const_cache_bind_device(dev);
    ez_bind_device(dev);

    float span[4][4] = {{1,2,3,4},{5,6,7,8},{9,10,11,12},{13,14,15,16}};
    float iso[4] = {99,98,97,96};
    cached_set_vs_const_f(dev, 62, span[0], 4);
    cached_set_vs_const_f(dev, 70, iso, 1);
    CHECK(log_vs_calls == 0, "SetVSConstF deferred before flush");

    float read_vs[4] = {0};
    cached_get_vs_const_f(dev, 70, read_vs, 1);
    CHECK(read_vs[0] == 99.f && read_vs[3] == 96.f && log_vs_calls == 0,
          "GetVSConstF reads deferred shadow value without flushing");

    const_cache_flush_constants(dev);
    CHECK(log_vs_calls == 2 && last_vs_starts[0] == 62 && last_vs_counts[0] == 4
          && last_vs_starts[1] == 70 && last_vs_counts[1] == 1,
          "word-boundary span 62..65 does not swallow isolated slot 70");
    CHECK(gpu_vs[70][0] == 99.f, "slot 70 reached device");

    float pval[4] = {0.25f, 0.5f, 0.75f, 1.f}, read_ps[4] = {0};
    cached_set_ps_const_f(dev, 4, pval, 1);
    cached_get_ps_const_f(dev, 4, read_ps, 1);
    CHECK(read_ps[1] == 0.5f && read_ps[3] == 1.f && log_ps_calls == 0,
          "GetPSConstF reads deferred shadow value without flushing");

    float pz[4] = {0.f, 0.f, 0.f, 0.f}, nz[4] = {-0.f, 0.f, 0.f, 0.f};
    cached_set_vs_const_f(dev, 5, pz, 1);
    const_cache_flush_constants(dev);
    u32 before = log_vs_calls;
    cached_set_vs_const_f(dev, 5, nz, 1);
    const_cache_flush_constants(dev);
    CHECK(log_vs_calls == before + 1, "-0.0f vs +0.0f triggers upload");

    void *fake_tex = (void *)0x12345678;
    cached_set_texture(dev, 0, fake_tex);
    u32 tc0 = log_tex_calls;
    cached_set_texture(dev, 0, fake_tex);
    CHECK(log_tex_calls == tc0, "duplicate SetTexture elided");
    const_cache_drop_tex(fake_tex);
    cached_set_texture(dev, 0, fake_tex);
    CHECK(log_tex_calls == tc0 + 1, "const_cache_drop_tex defeats ABA pointer reuse");

    void *ps_vt[4] = {NULL, (void *)m_addref, NULL, NULL};
    void *ps_obj = ps_vt;
    void *fake_ps = &ps_obj;
    struct ez_ps *pe = ez_ps_insert(fake_ps);
    *pe = (struct ez_ps){fake_ps, NULL, EZ_PS_SAFE, 0, 0, 0, 0, -1, -1, -1};
    ez_set_ps(dev, fake_ps);
    ez_set_rs(dev, 15, 1);
    ez_set_rs(dev, 27, 1);
    ez_set_rs(dev, 25, 5);
    ez_set_rs(dev, 24, 192);
    ez_set_rs(dev, 19, 5);
    ez_set_rs(dev, 20, 6);
    ez_set_rs(dev, 14, 1);
    last_rs_n = log_rs_calls = log_dip_calls = 0;
    ez_draw_indexed(dev, m_dip, 4, 0, 0, 4, 0, 2);
    u32 rs_after_1 = log_rs_calls;

    u32 got_rs15 = 99, got_rs27 = 99;
    ez_get_rs(dev, 15, &got_rs15);
    ez_get_rs(dev, 27, &got_rs27);
    CHECK(hw_rs[15] == 0 && hw_rs[27] == 0 && got_rs15 == 1 && got_rs27 == 1,
          "GetRenderState returns logical 15/27 even while hardware overrides them to 0");

    void *got_ps = NULL;
    u32 ar0 = log_addref;
    ez_get_ps(dev, &got_ps);
    CHECK(got_ps == fake_ps && log_addref == ar0 + 1, "GetPixelShader returns logical shader and AddRefs");

    ez_draw_indexed(dev, m_dip, 4, 0, 0, 4, 0, 2);
    CHECK(log_rs_calls == rs_after_1 && log_dip_calls == 2,
          "second consecutive opaque draw emits zero 15/27 SetRenderState ping-pong");

    ez_set_rs(dev, 14, 0);
    ez_set_rs(dev, 25, 4);
    ez_draw_indexed(dev, m_dip, 4, 0, 0, 4, 0, 2);
    CHECK(log_rs_calls == rs_after_1 && log_dip_calls == 2,
          "skipped Pass-2 draw emits zero SetRenderState and zero DIP calls");

    ez_set_rs(dev, 14, 1);
    ez_set_rs(dev, 25, 5);
    ez_draw_indexed(dev, m_dip, 4, 0, 0, 4, 0, 2);
    CHECK(log_rs_calls == rs_after_1 && log_dip_calls == 3,
          "Pass-1 after skipped Pass-2 emits zero redundant 14/25 toggles");

    last_rs_n = 0;
    ez_flush_rs(dev, 0, 0);
    int saw15 = 0, saw27 = 0;
    for (u32 i = 0; i < last_rs_n; i++) {
        if (last_rs_state[i] == 15 && last_rs_val[i] == 1) saw15 = 1;
        if (last_rs_state[i] == 27 && last_rs_val[i] == 1) saw27 = 1;
    }
    CHECK(saw15 && saw27, "ez_flush_rs(dev, 0, 0) restores logical 15=1 and 27=1 before state-block capture");

    void *recorded_sb = NULL;
    ez_begin_sb(dev);
    CHECK(const_cache_recording == 1, "BeginStateBlock enables passthrough recording mode");
    u32 rs_rec = log_rs_calls;
    ez_set_rs(dev, 15, 1);
    CHECK(log_rs_calls == rs_rec + 1, "SetRenderState passes directly through during BeginStateBlock");
    ez_end_sb(dev, &recorded_sb);
    CHECK(const_cache_recording == 0 && recorded_sb == &sb_obj, "EndStateBlock exits recording mode");
    typedef long(__stdcall *sb_op_fn)(void *);
    ((sb_op_fn)(*(void ***)recorded_sb)[5])(recorded_sb);
    CHECK(log_sb_apply == 1 && !ez_rs_log_valid[15] && !vs_const_valid[70],
          "StateBlock Apply invalidates cached RS and constant state");

    struct ez_ps nan_ps = {fake_ps, NULL, EZ_PS_SAFE, 0, 0, 0, 0, 0, 1, 2};
    ez_cur_ps_e = &nan_ps;
    float nan_lm[4] = {NAN, 0.f, 0.f, 1.f};
    float ok_lm[4] = {1.f, 0.f, 0.f, 1.f};
    float nan_vsam[4] = {0.f, NAN, 1.f, 1.f};
    float ok_vsam[4] = {0.f, 0.f, 1.f, 1.f};
    float nan_cd[4] = {1.f, 1.f, 1.f, NAN};
    float ok_cd[4] = {1.f, 1.f, 1.f, 1.f};
    cached_set_ps_const_f(dev, 0, ok_vsam, 1);
    cached_set_ps_const_f(dev, 1, ok_cd, 1);
    cached_set_ps_const_f(dev, 2, ok_lm, 1);
    CHECK(ez_prove_opaque_alpha() == 1, "valid opacity constants prove opaque");
    cached_set_ps_const_f(dev, 2, nan_lm, 1);
    CHECK(ez_prove_opaque_alpha() == 0, "NaN lmtrans rejects opacity proof");
    cached_set_ps_const_f(dev, 2, ok_lm, 1);
    cached_set_ps_const_f(dev, 0, nan_vsam, 1);
    CHECK(ez_prove_opaque_alpha() == 0, "NaN vsamap rejects opacity proof");
    cached_set_ps_const_f(dev, 0, ok_vsam, 1);
    cached_set_ps_const_f(dev, 1, nan_cd, 1);
    CHECK(ez_prove_opaque_alpha() == 0, "NaN cDiff rejects opacity proof");

    float sh_nan_stages[4] = {NAN, 0.f, 0.f, 0.f};
    float sh_one_stage[4] = {1.f, 0.f, 0.f, 0.f};
    float sh_nan_a[4] = {0.f, NAN, 1.f, 0.f};
    float sh_nan_ref[4] = {0.f, 0.f, 0.f, NAN};
    cached_set_ps_const_f(dev, 0, sh_nan_stages, 1);
    CHECK(ez_prove_shadow_nokill() == 0, "NaN shadow stages rejects nokill proof");
    cached_set_ps_const_f(dev, 0, sh_one_stage, 1);
    cached_set_ps_const_f(dev, 1, sh_nan_a, 1);
    cached_set_ps_const_f(dev, 2, ok_cd, 1);
    CHECK(ez_prove_shadow_nokill() == 0, "NaN shadow alpha rejects nokill proof");
    cached_set_ps_const_f(dev, 1, ok_vsam, 1);
    cached_set_ps_const_f(dev, 2, sh_nan_ref, 1);
    CHECK(ez_prove_shadow_nokill() == 0, "NaN shadow ref rejects nokill proof");
}

int main(void)
{
    test_mip_opacity();
    test_vb_and_shader_parsers();
    test_const_cache_and_lazy_rs();
    printf("fails %d\n", fail_count);
    return fail_count != 0;
}
'''

STOCK_DIFF_PROGRAM = r'''
#include <windows.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

#define SSE_FLOATS __attribute__((target("sse2,fpmath=sse")))
#define SSE_VECTORS __attribute__((target("sse2")))
#define CALLED_BY_GAME __attribute__((force_align_arg_pointer))
#define GAME_CALL_CLOBBERS "edx", "cc", "memory", "st(1)", "st(2)", "st(3)", "st(4)", "st(5)", "st(6)", "st(7)"
#define RWORD(x, n) (*(u32 *)((u8 *)(x) + (n)))
#define RP(x, n) (*(u8 **)((u8 *)(x) + (n)))

struct decoded_motion { float length, end; };
static u32 decoded_evictions;
static const struct decoded_motion *decoded_prepare(const u8 *clip) { (void)clip; return NULL; }
static int decoded_pose_from(const u8 *pose, const struct decoded_motion *d, float t) { (void)pose; (void)d; (void)t; return 0; }
static void pose_at_rest(const u8 *pose) { (void)pose; }
static void pose_in_motion(const u8 *pose, int layer, const u8 *clip, float t) { (void)pose; (void)layer; (void)clip; (void)t; }
static int work_begin(void (*fn)(unsigned, unsigned, void *), void *ctx, unsigned count, unsigned least)
{
    (void)least;
    for (unsigned i = 0; i < count; i++)
        fn(i, 0, ctx);
    return 0;
}
static void work_join(void) {}
static void work_parallel(void (*fn)(unsigned, unsigned, void *), void *ctx, unsigned count, unsigned least)
{
    work_begin(fn, ctx, count, least);
}
#include "pose_parallel.h"

static u32 rng = 0x12345678u;
static u32 rnd(void) { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; return rng; }
static float rf(void) { return ((int)(rnd() & 0xffffu) - 32768) * (1.f / 4096.f); }

static int fail_count;
#define CHECK(cond, msg) do { if (!(cond)) { printf("FAIL: %s\n", msg); fail_count++; } } while (0)

static u32 call_mat3_edx(void *fn, float *out, const float *in, u32 *edx_after)
{
    u32 d = 0xdeadbeefu, ret;
    __asm__ volatile("pushl %3; pushl %2; call *%4; addl $8, %%esp"
                     : "=a"(ret), "+d"(d)
                     : "r"(out), "r"(in), "r"(fn)
                     : "ecx", "cc", "memory", "st", "st(1)", "st(2)", "st(3)", "st(4)", "st(5)", "st(6)", "st(7)");
    *edx_after = d;
    return ret;
}

static void call_quad_edx(void *fn, void *tree, struct quad_out *out, const struct quad_node *root, const float *rect,
                          u32 *edx_after)
{
    const void *args[4] = {tree, out, root, rect};
    u32 d = 0xcafebabeu;
    __asm__ volatile("pushl 12(%1); pushl 8(%1); pushl 4(%1); pushl (%1); call *%2; addl $16, %%esp"
                     : "+d"(d)
                     : "r"(args), "r"(fn)
                     : "eax", "ecx", "cc", "memory", "st", "st(1)", "st(2)", "st(3)", "st(4)", "st(5)", "st(6)", "st(7)");
    *edx_after = d;
}

static u8 game_mem[0x1200000];

int main(void)
{
    DWORD was;
    FILE *f = fopen("game.bin", "rb");
    if (!f || (u32)game_mem > 0x400000 || !VirtualProtect((void *)0x400000, 0x1020000, PAGE_EXECUTE_READWRITE, &was))
        return 3;
    fread((void *)0x400000, 1, 0x1000000, f);
    fclose(f);
    *(u32 *)0x7ab2e4 = 0x5f3829;
    *(u32 *)0x1413110 = 1;
    u16 cw = 0x007f;
    __asm__ volatile("fldcw %0" : : "m"(cw));

    typedef float *(__stdcall *mul_fn)(float *, const float *, const float *);
    for (int t = 0; t < 40; t++) {
        float a[16], b[16], r_stock[16], r_ours[16];
        for (int i = 0; i < 16; i++) a[i] = rf(), b[i] = rf();
        ((mul_fn)0x5f3829)(r_stock, a, b);
        if (t % 3 == 0) {
            memcpy(r_ours, a, 64);
            fast_matrix_mul(r_ours, r_ours, b);
        } else if (t % 3 == 1) {
            memcpy(r_ours, b, 64);
            fast_matrix_mul(r_ours, a, r_ours);
        } else {
            fast_matrix_mul(r_ours, a, b);
        }
        for (int i = 0; i < 16; i++)
            CHECK(fabsf(r_stock[i] - r_ours[i]) <= 1e-5f, "fast_matrix_mul matches stock");
    }

    typedef u8(__thiscall *vne_fn)(const float *, const float *);
    float v1[4] = {0.f, 1.f, -2.f, 3.f}, v2[4] = {-0.f, 1.f, -2.f, 3.f};
    CHECK(((vne_fn)0x5b7c90)(v1, v2) == fast_vec4_ne(v1, v2) && fast_vec4_ne(v1, v2) == 0, "vec4_ne -0.0==+0.0");
    v2[2] = NAN;
    v1[2] = NAN;
    CHECK(((vne_fn)0x5b7c90)(v1, v2) == fast_vec4_ne(v1, v2) && fast_vec4_ne(v1, v2) == 1, "vec4_ne NaN!=NaN");

    typedef void(__cdecl *mv_fn)(float *, const float *, const float *);
    for (int t = 0; t < 20; t++) {
        float m[16], v[4], rs[4], ro[4];
        for (int i = 0; i < 16; i++) m[i] = rf();
        for (int i = 0; i < 4; i++) v[i] = rf();
        ((mv_fn)0x413160)(rs, m, v);
        memcpy(ro, v, 16);
        fast_mat4_vec4(ro, m, ro);
        for (int i = 0; i < 4; i++)
            CHECK(fabsf(rs[i] - ro[i]) <= 1e-5f, "fast_mat4_vec4 matches stock");
    }

    for (int t = 0; t < 30; t++) {
        float in[16] = {0}, rs[16], ro[16];
        for (int i = 0; i < 16; i++) rs[i] = ro[i] = 7.5f;
        if (t == 0) {
            in[0] = 1e-4f, in[5] = 1e-4f, in[10] = 1e-4f;
        } else {
            for (int r = 0; r < 3; r++) for (int c = 0; c < 3; c++) in[r * 4 + c] = rf();
            in[0] += 2.f, in[5] += 2.f, in[10] += 2.f;
        }
        u32 edx1 = 0, edx2 = 0;
        call_mat3_edx((void *)0x60ef80, rs, in, &edx1);
        if (t == 1) {
            memcpy(ro, in, 64);
            call_mat3_edx((void *)mat3_inv_entry, ro, ro, &edx2);
        } else {
            call_mat3_edx((void *)mat3_inv_entry, ro, in, &edx2);
        }
        CHECK(edx2 == 0xdeadbeefu, "mat3_inv_entry preserves edx");
        for (int i = 0; i < 16; i++)
            CHECK(fabsf(rs[i] - ro[i]) <= 1e-4f, "mat3_inv_entry matches stock");
    }

    struct quad_node nodes[7];
    memset(nodes, 0, sizeof nodes);
    nodes[0] = (struct quad_node){0, 0, 0, 0, 100, 10, {0,0}, {&nodes[1], &nodes[2], &nodes[3], &nodes[4]}};
    nodes[1] = (struct quad_node){-50, 0, -50, 0, 50, 11, {0,0}, {&nodes[5], NULL, NULL, NULL}};
    nodes[2] = (struct quad_node){50, 0, -50, 0, 50, 12, {0,0}, {NULL, NULL, NULL, &nodes[6]}};
    nodes[3] = (struct quad_node){-50, 0, 50, 0, 50, 13, {0,0}, {NULL, NULL, NULL, NULL}};
    nodes[4] = (struct quad_node){50, 0, 50, 0, 50, 14, {0,0}, {NULL, NULL, NULL, NULL}};
    nodes[5] = (struct quad_node){-75, 0, -75, 0, 25, 15, {0,0}, {NULL, NULL, NULL, NULL}};
    nodes[6] = (struct quad_node){75, 0, -25, 0, 25, 16, {0,0}, {NULL, NULL, NULL, NULL}};
    float rects[5][4] = {
        {-100, 100, -100, 100},
        {-100, 0, -100, 0},
        {0, 100, -100, 100},
        {-100, -100, -100, 100},
        {NAN, 100, -100, 100},
    };
    for (int r = 0; r < 5; r++) {
        struct quad_out os, oo;
        memset(&os, 0, sizeof os);
        memset(&oo, 0, sizeof oo);
        u32 edx1 = 0, edx2 = 0;
        call_quad_edx((void *)0x42f6b0, NULL, &os, &nodes[0], rects[r], &edx1);
        call_quad_edx((void *)quad_query_entry, NULL, &oo, &nodes[0], rects[r], &edx2);
        CHECK(edx2 == 0xcafebabeu, "quad_query_entry preserves edx");
        CHECK(os.count == oo.count && memcmp(os.items, oo.items, os.count * 4) == 0,
              "quad_query_entry matches stock DFS order and NaN/boundary semantics");
    }

    typedef void(__cdecl *sc_fn)(float, float *, float *);
    float angles[] = {0.f, -0.f, 0.3f, 0.7f, 1.0f, 1.5707963f, 3.1415927f, -4.5f, 30.f, -50.f};
    for (size_t i = 0; i < sizeof angles / sizeof *angles; i++) {
        float ss, sc, os, oc;
        ((sc_fn)0x412cb0)(angles[i], &ss, &sc);
        fast_sin_cos(angles[i], &os, &oc);
        CHECK(fabsf(ss - os) <= 5e-6f && fabsf(sc - oc) <= 5e-6f, "fast_sin_cos matches stock");
    }
    float bad_angles[] = {INFINITY, -INFINITY, NAN, 1e20f, -1e20f};
    for (size_t i = 0; i < sizeof bad_angles / sizeof *bad_angles; i++) {
        float os = 9.f, oc = 9.f;
        fast_sin_cos(bad_angles[i], &os, &oc);
        CHECK(os == 0.f && oc == 1.f, "fast_sin_cos terminates cleanly on non-finite or huge angle");
    }

    struct { u32 f; u16 a, b, c, bones; } hdr = {0, 0, 0, 0, 2};
    const void *skel[2] = {&hdr, NULL};
    float ms[2][16], mo[2][16], scales[2][4] = {{2.f, 3.f, 4.f, 0.f}, {1.f, 1.f, 1.f, 0.f}};
    for (int b = 0; b < 2; b++) for (int i = 0; i < 16; i++) ms[b][i] = mo[b][i] = rf();
    ms[0][3] = mo[0][3] = -0.f;
    u32 nan_bits = 0x7fc12345u;
    memcpy(&ms[0][7], &nan_bits, 4);
    memcpy(&mo[0][7], &nan_bits, 4);
    u8 pose_s[64] = {0}, pose_o[64] = {0};
    *(void **)(pose_s + 0x10) = ms;
    *(void **)(pose_o + 0x10) = mo;
    typedef void(__thiscall *sb_fn)(void *, const void *, const void *);
    ((sb_fn)0x620770)(pose_s, skel, scales);
    fast_scale_bones(pose_o, (const u8 *const *)skel, scales);
    CHECK(memcmp(ms, mo, sizeof ms) == 0, "fast_scale_bones bit-identical incl col 3 -0.0f and NaN");

    u8 dst_s[256], dst_o[256];
    memset(dst_s, 0xaa, sizeof dst_s);
    memset(dst_o, 0xaa, sizeof dst_o);
    u8 rctx_s[0x50] = {0}, rctx_o[0x50] = {0};
    *(u8 **)(rctx_s + 0x44) = dst_s;
    *(u8 **)(rctx_o + 0x44) = dst_o;
    float bm[16];
    for (int i = 0; i < 16; i++) bm[i] = rf();
    typedef void(__thiscall *bt_fn)(void *, u32, const float *);
    ((bt_fn)0x5b7fb0)(rctx_s, 1, bm);
    fast_bone_transpose(rctx_o, 1, bm);
    CHECK(memcmp(dst_s, dst_o, sizeof dst_s) == 0, "fast_bone_transpose matches stock 0x5B7FB0");

    u8 up_buf[0x40 + 3 * 48], up_ref[0x40 + 3 * 48];
    memset(up_buf, 0, sizeof up_buf);
    memset(up_ref, 0, sizeof up_ref);
    u8 up_rctx[0x50] = {0}, up_gfx[0x20] = {0}, up_robj[0x10] = {0};
    *(u8 **)(up_rctx + 0x44) = up_buf;
    *(u8 **)(up_gfx + 0x14) = up_rctx;
    float bank0[2][16], bank1[1][16];
    u8 inv0_mem[0x10 + 64] = {0}, inv1_mem[0x10 + 64] = {0};
    for (int i = 0; i < 16; i++) {
        bank0[0][i] = rf();
        bank0[1][i] = rf();
        bank1[0][i] = rf();
        ((float *)(inv0_mem + 0x10))[i] = rf();
        ((float *)(inv1_mem + 0x10))[i] = rf();
    }
    const u8 *banks[2] = {(const u8 *)bank0, (const u8 *)bank1};
    *(const u8 *const **)(up_robj + 8) = banks;
    u8 mod0[0x50] = {0}, mod1[0x50] = {0};
    *(const u8 **)(mod0 + 0x40) = inv0_mem;
    *(const u8 **)(mod1 + 0x40) = inv1_mem;
    u32 entries[9] = {
        0u, 0u, 0u,
        0u, 0u, 1u,
        0x80000000u, 0u, 0x80000000u,
    };
    entries[6] = 0x80000000u;
    entries[7] = 1u;
    entries[8] = 0x80000000u;
    fast_upload_bones(entries, 3, up_gfx, up_robj, mod0, mod1);
    u8 ref_rctx[0x50] = {0};
    *(u8 **)(ref_rctx + 0x44) = up_ref;
    ((bt_fn)0x5b7fb0)(ref_rctx, 0, bank0[0]);
    float prod1[16], prod2[16];
    ((mul_fn)0x5f3829)(prod1, (const float *)(inv0_mem + 0x10), bank0[1]);
    ((bt_fn)0x5b7fb0)(ref_rctx, 1, prod1);
    ((mul_fn)0x5f3829)(prod2, (const float *)(inv1_mem + 0x10), bank1[0]);
    ((bt_fn)0x5b7fb0)(ref_rctx, 2, prod2);
    const float *got_f = (const float *)(up_buf + 0x40);
    const float *exp_f = (const float *)(up_ref + 0x40);
    for (int i = 0; i < 36; i++)
        CHECK(fabsf(got_f[i] - exp_f[i]) <= 1e-5f * (1.f + fabsf(exp_f[i])),
              "fast_upload_bones matches transpose-only, model inv0, and alt_model inv1");

    u8 zb[64];
    memset(zb, 0x77, sizeof zb);
    fast_zero_blocks(zb, 3);
    int zok = 1;
    for (int i = 0; i < 48; i++) if (zb[i] != 0) zok = 0;
    for (int i = 48; i < 64; i++) if (zb[i] != 0x77) zok = 0;
    CHECK(zok, "fast_zero_blocks zeroes exact count*16 bytes");

    struct { u32 flags; u16 pad, ids, pad2, bones; short skip[4]; } shdr = {0, 0, 0, 0, 3, {2, 0, 0, 0}};
    u8 nodes_mem[3 * 0x30];
    memset(nodes_mem, 0, sizeof nodes_mem);
    *(int *)(nodes_mem + 1 * 0x30 + 0xc) = 0;
    *(int *)(nodes_mem + 2 * 0x30 + 0xc) = 1;
    const void *skel_pair[2] = {&shdr, nodes_mem};
    const void *skel_list[1] = {skel_pair};
    const void *group[4] = {0, 0, 0, skel_list};
    const void *model[13] = {0};
    model[12] = group;
    float root_m[16], tm_s[3][16], tm_o[3][16], tsc[3][4] = {{1,1,1,0}, {1.5f,0.5f,2.f,0}, {1,1,1,0}};
    for (int i = 0; i < 16; i++) root_m[i] = rf();
    for (int b = 0; b < 3; b++) for (int i = 0; i < 16; i++) tm_s[b][i] = tm_o[b][i] = rf();
    u8 ps_buf[0x40] = {0}, po_buf[0x40] = {0};
    *(const void **)(ps_buf + 0xc) = model; *(void **)(ps_buf + 0x10) = tm_s;
    *(const void **)(po_buf + 0xc) = model; *(void **)(po_buf + 0x10) = tm_o;
    typedef void(__thiscall *tree_fn)(void *, const float *, const float *);
    ((tree_fn)0x622960)(ps_buf, root_m, tsc[0]);
    fast_bone_tree(po_buf, root_m, tsc[0]);
    for (int b = 0; b < 3; b++)
        for (int i = 0; i < 16; i++)
            CHECK(fabsf(tm_s[b][i] - tm_o[b][i]) <= 1e-5f * (1.f + fabsf(tm_s[b][i])),
                  "fast_bone_tree matches stock 0x622960");

    struct { u32 flags; u16 pad, ids, pad2, bones; short skip[4]; } mhdr = {1u << 1, 0, 0, 0, 4, {1, 1, 0, 0}};
    u8 mnodes[4 * 0x30];
    memset(mnodes, 0, sizeof mnodes);
    *(int *)(mnodes + 0 * 0x30 + 0xc) = -1;
    *(int *)(mnodes + 1 * 0x30 + 0xc) = 0;
    *(int *)(mnodes + 2 * 0x30 + 0xc) = -1;
    *(int *)(mnodes + 3 * 0x30 + 0xc) = 2;
    const void *mskel[2] = {&mhdr, mnodes};
    const void *mskel_list[1] = {mskel};
    const void *mgroup[4] = {0, 0, 0, mskel_list};
    const void *mmodel[13] = {0};
    mmodel[12] = mgroup;
    float mm[4][16], mm_orig[4][16], msc[4][4] = {{1,1,1,0}, {1,1,1,0}, {1,1,1,0}, {1,1,1,0}};
    for (int b = 0; b < 4; b++) for (int i = 0; i < 16; i++) mm[b][i] = mm_orig[b][i] = rf();
    u8 mpose[0x40] = {0};
    *(const void **)(mpose + 0xc) = mmodel;
    *(void **)(mpose + 0x10) = mm;
    fast_bone_tree(mpose, root_m, msc[0]);
    float exp2[16], exp3[16];
    ((mul_fn)0x5f3829)(exp2, mm_orig[2], root_m);
    ((mul_fn)0x5f3829)(exp3, mm_orig[3], exp2);
    for (int i = 0; i < 16; i++)
        CHECK(fabsf(mm[2][i] - exp2[i]) <= 1e-5f * (1.f + fabsf(exp2[i]))
              && fabsf(mm[3][i] - exp3[i]) <= 1e-5f * (1.f + fabsf(exp3[i])),
              "fast_bone_tree skips secondary root par=-1 without OOB read");

    printf("fails %d\n", fail_count);
    return fail_count != 0;
}
'''


@pytest.mark.linux_only("compiles and runs C runtime helpers through MinGW and Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_early_z_and_const_cache_invariants(tmp_path: Path, wine_prefix) -> None:
    """Bugs: DXT1 c0<=c1 or DXT5 a0==a1==255 idx-6 misclassified as opaque; VB color0 scan misses a non-FF byte;
    shader hash stops on 0x0000FFFF inside a comment; texkill stripping corrupts adjacent tokens; word-boundary
    constant flush drops an isolated dirty slot in the next word; -0.0f coalesced with +0.0f; GetVSConstF/GetPSConstF/
    GetRenderState/GetPixelShader return stale hardware values instead of logical shadows; texture ABA reuse skips
    rebind; consecutive opaque draws ping-pong RS 15/27; skipped Pass-2 draws emit RS or DIP calls; state-block
    record/apply fails to flush or invalidate caches; NaN shader constants bypass opacity or shadow-nokill proofs."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    (tmp_path / "ez_test.c").write_text(SYNTHETIC_CACHE_EZ, encoding="utf-8")
    subprocess.run(
        ["i686-w64-mingw32-gcc", "-std=gnu11", "-O2", "-Wall", "-Werror", "-I", str(layout.C_SOURCE.parent),
         "ez_test.c", "-o", "ez_test.exe"],
        cwd=tmp_path, check=True,
    )
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "ez_test.exe"], cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0 and "fails 0" in done.stdout, done.stdout + done.stderr


@pytest.mark.linux_only("runs stock game math and bone routines alongside SSE2 replacements in Wine")
@pytest.mark.skipif(os.environ.get("WOZMOD_RUNTIME_COMPILE") != "1", reason="set WOZMOD_RUNTIME_COMPILE=1")
def test_pose_parallel_hooks_match_stock_exe(tmp_path: Path, wine_prefix) -> None:
    """Bugs: SSE2 matrix multiply fails on aliased out==a/out==b; vec4_ne mishandles -0.0f or NaN; mat3_inv writes
    on singular determinant or clobbers edx; quad_query alters DFS order, mishandles NaN, or clobbers edx; sin_cos
    drifts at quadrant boundaries or hangs on Inf/NaN/huge angles; scale_bones alters column 3 -0.0f/NaN;
    bone_transpose, upload_bones, or multi-root bone_tree diverges from stock 0x5B7FB0 / 0x622960."""
    if not (shutil.which("i686-w64-mingw32-gcc") and shutil.which("wine")):
        pytest.skip("i686-w64-mingw32-gcc or wine absent")
    exe = Path(os.environ.get("WOZMOD_GAME") or "", "OROCHI_Z.exe")
    if not exe.is_file():
        pytest.skip("set WOZMOD_GAME to the stock game folder")
    stock = exe.read_bytes()
    image = bytearray()
    for section in pe.layout(stock)["sections"]:
        image[section["rva"]:] = bytes(section["rva"] - len(image)) if section["rva"] > len(image) else b""
        image += stock[section["raw"]:section["raw"] + section["raw_size"]]
    (tmp_path / "game.bin").write_bytes(image)
    (tmp_path / "diff.c").write_text(STOCK_DIFF_PROGRAM, encoding="utf-8")
    subprocess.run(
        ["i686-w64-mingw32-gcc", "-std=gnu11", "-O2", "-w", "-Wl,--image-base,0x300000", "-Wl,--disable-dynamicbase",
         "-I", str(layout.C_SOURCE.parent), "diff.c", "-o", "diff.exe"],
        cwd=tmp_path, check=True,
    )
    env = wine_prefix("winedbg.exe=d;mscoree,mshtml=")
    done = subprocess.run(["wine", "diff.exe"], cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0 and "fails 0" in done.stdout, done.stdout + done.stderr
