//! Fast LZP2 and DXT5 codecs, each giving the same bytes as the Python codec in wozmod, and the audio alignment
//! (align.rs), the mouth shapes learned from speech (lips.rs) and the phones of speech (speech.rs, PocketSphinx),
//! and the optimal alignments of two stage scripts' command streams (streams.rs), which have no Python twin, and the
//! per-pixel loops of reading the lettering faces (pixels.rs).

mod align;
#[cfg(feature = "cuda")]
mod cuda;
mod lips;
mod network;
mod pixels;
mod scenes;
mod separator;
mod speech;
mod streams;
mod vulkan;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyBytes;
use std::cell::RefCell;
use std::collections::HashMap;

const MAX_LITERAL: usize = 0x3F;
const MAX_MATCH: usize = 18;
const WINDOW: usize = 0x800;
const MAX_REPEAT: usize = 0x3F03;
const HASH_BITS: u32 = 16;

fn hash3(data: &[u8], at: usize) -> usize {
    let key = u32::from(data[at]) | u32::from(data[at + 1]) << 8 | u32::from(data[at + 2]) << 16;
    (key.wrapping_mul(0x9E37_79B1) >> (32 - HASH_BITS)) as usize
}

/// Greedy parse: a run of 4+ equal bytes, else the longest (then nearest) back-reference, else literals.
fn encode_stream(data: &[u8]) -> Vec<u8> {
    let n = data.len();
    let mut head = vec![u32::MAX; 1 << HASH_BITS];
    let mut back = vec![0u16; n];
    let mut stop = vec![false; n];
    let earlier = |back: &[u16], at: usize| (back[at] != 0).then(|| at - usize::from(back[at]));
    for q in 0..n.saturating_sub(2) {
        let bucket = hash3(data, q);
        let mut source = (head[bucket] != u32::MAX).then(|| head[bucket] as usize);
        while let Some(s) = source.filter(|&s| q - s <= WINDOW) {
            if data[s..s + 3] == data[q..q + 3] {
                stop[q] = true;
                break;
            }
            source = earlier(&back, s);
        }
        if head[bucket] != u32::MAX && q - head[bucket] as usize <= WINDOW {
            back[q] = (q - head[bucket] as usize) as u16;
        }
        head[bucket] = q as u32;
    }
    let mut start = 0;
    while start < n {
        let mut end = start + 1;
        while end < n && data[end] == data[start] {
            end += 1;
        }
        if end - start >= 4 {
            stop[start] = true;
        }
        start = end;
    }

    let mut out = Vec::with_capacity(n / 2 + 16);
    let mut pos = 0;
    while pos < n {
        if stop[pos] {
            let mut repeat = 1;
            if pos + 4 <= n && data[pos + 1..pos + 4].iter().all(|&b| b == data[pos]) {
                let cap = (pos + MAX_REPEAT).min(n);
                repeat = data[pos..cap].iter().take_while(|&&b| b == data[pos]).count();
            }
            let (mut length, mut distance) = (0, 0);
            let limit = MAX_MATCH.min(n - pos);
            let mut source = earlier(&back, pos);
            while let Some(s) = source.filter(|&s| pos - s <= WINDOW) {
                let mut k = 0;
                while k < limit && data[s + k] == data[pos + k] {
                    k += 1;
                }
                if k > length {
                    length = k;
                    distance = pos - s;
                    if k == limit {
                        break;
                    }
                }
                source = earlier(&back, s);
            }
            if length < 3 {
                length = 0;
            }
            if repeat >= 4 && (repeat > length || repeat > MAX_MATCH) {
                let coded = repeat - 4;
                out.extend([0x40 | (coded >> 8) as u8, coded as u8, data[pos]]);
                pos += repeat;
                continue;
            }
            if length >= 3 {
                let coded = distance - 1;
                out.extend([0x80 | ((length - 3) << 3) as u8 | (coded >> 8) as u8, coded as u8]);
                pos += length;
                continue;
            }
        }
        let begin = pos;
        let cap = n.min(begin + MAX_LITERAL);
        pos += 1;
        while pos < cap && !stop[pos] {
            pos += 1;
        }
        out.push((pos - begin) as u8);
        out.extend_from_slice(&data[begin..pos]);
    }
    out.push(0);
    while out.len() % 16 != 0 {
        out.push(0);
    }
    out
}

#[pyfunction]
fn lzp2_encode_stream<'py>(py: Python<'py>, data: &[u8]) -> Bound<'py, PyBytes> {
    let stream = py.detach(|| encode_stream(data));
    PyBytes::new(py, &stream)
}

fn decode_stream(stream: &[u8], expected: usize) -> Result<(Vec<u8>, usize), &'static str> {
    let mut out: Vec<u8> = Vec::with_capacity(expected.min(1 << 28));
    let mut pos = 0;
    while pos < stream.len() {
        let token = stream[pos];
        pos += 1;
        if token == 0 {
            if stream[pos..].iter().any(|&b| b != 0) {
                return Err("LZP2 stream padding is not zero");
            }
            if out.len() != expected {
                return Err("LZP2 output size does not match its declared size");
            }
            return Ok((out, pos));
        } else if token < 0x40 {
            let end = pos + token as usize;
            if end > stream.len() {
                return Err("LZP2 literal run is truncated");
            }
            out.extend_from_slice(&stream[pos..end]);
            pos = end;
        } else if token < 0x80 {
            if pos + 2 > stream.len() {
                return Err("LZP2 repeated-byte run is truncated");
            }
            let run = (usize::from(token & 0x3F) << 8 | usize::from(stream[pos])) + 4;
            out.resize(out.len() + run, stream[pos + 1]);
            pos += 2;
        } else {
            if pos >= stream.len() {
                return Err("LZP2 back-reference is truncated");
            }
            let run = usize::from((token >> 3) & 0x0F) + 3;
            let distance = (usize::from(token & 7) << 8 | usize::from(stream[pos])) + 1;
            pos += 1;
            if distance > out.len() {
                return Err("LZP2 back-reference exceeds output");
            }
            let start = out.len() - distance;
            for k in 0..run {
                out.push(out[start + k]);
            }
        }
        if out.len() > expected {
            return Err("LZP2 output exceeds its declared size");
        }
    }
    Err("LZP2 stream has no end token")
}

#[pyfunction]
fn lzp2_decode_stream<'py>(
    py: Python<'py>,
    stream: &[u8],
    expected_size: usize,
) -> PyResult<(Bound<'py, PyBytes>, usize)> {
    let (out, used) = py
        .detach(|| decode_stream(stream, expected_size))
        .map_err(PyValueError::new_err)?;
    Ok((PyBytes::new(py, &out), used))
}

/// RGB565 of a colour, rounded as the Python encoder does.
fn to565(c: [i32; 3]) -> i32 {
    ((c[0] * 31 + 127) / 255) << 11 | ((c[1] * 63 + 127) / 255) << 5 | (c[2] * 31 + 127) / 255
}

fn from565(v: i32) -> [i32; 3] {
    let (r, g, b) = ((v >> 11) & 0x1F, (v >> 5) & 0x3F, v & 0x1F);
    [r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2]
}

type Pixel = [i32; 4];

/// The endpoints from the darkest and brightest pixel (by channel sum, then red, green, blue).
fn endpoints(pixels: &[Pixel; 16], visible: i32) -> (i32, i32) {
    let any = pixels.iter().any(|p| p[3] >= visible);
    let key = |p: &Pixel| (p[0] + p[1] + p[2], p[0], p[1], p[2]);
    let chosen = pixels.iter().filter(|p| !any || p[3] >= visible);
    let low = chosen.clone().map(key).min().unwrap();
    let high = chosen.map(key).max().unwrap();
    let (a, b) = (to565([low.1, low.2, low.3]), to565([high.1, high.2, high.3]));
    let (mut c0, mut c1) = (a.max(b), a.min(b));
    if c0 == c1 {
        if c0 < 0xFFFF {
            c0 += 1;
        } else {
            c1 -= 1;
        }
    }
    (c0, c1)
}

/// The four-colour palette a DXT5 block with these endpoints shows.
fn palette(c0: i32, c1: i32) -> [[i32; 3]; 4] {
    let (a, b) = (from565(c0), from565(c1));
    let mix = |l: i32, r: i32, d: i32| -> [i32; 3] { std::array::from_fn(|i| (a[i] * l + b[i] * r) / d) };
    [a, b, mix(2, 1, 3), mix(1, 2, 3)]
}

fn distance(p: &[i32; 3], c: &[i32; 3]) -> i32 {
    let (dr, dg, db) = (p[0] - c[0], p[1] - c[1], p[2] - c[2]);
    dr * dr + dg * dg + db * db
}

/// The nearest palette colour's index and squared distance, the lowest index on a tie.
fn nearest(p: &[i32; 3], pal: &[[i32; 3]; 4]) -> (u32, i32) {
    let mut best = (0u32, distance(p, &pal[0]));
    for i in 1..4 {
        let d = distance(p, &pal[i]);
        if d < best.1 {
            best = (i as u32, d);
        }
    }
    best
}

/// A colour and what an error in it costs (squared alpha).
type Weighted = ([i32; 3], i64);

fn color_error(colors: &[Weighted], c0: i32, c1: i32) -> i64 {
    let pal = palette(c0, c1);
    colors.iter().map(|(rgb, w)| w * i64::from(nearest(rgb, &pal).1)).sum()
}

fn rounded_quotient(numerator: i64, denominator: i64) -> i64 {
    (2 * numerator + denominator).div_euclid(2 * denominator)
}

/// Endpoints that best fit the pixels each palette index claims now; None when they cannot move.
fn least_squares_endpoints(colors: &[Weighted], c0: i32, c1: i32) -> Option<(i32, i32)> {
    const SHARES: [(i64, i64); 4] = [(3, 0), (0, 3), (2, 1), (1, 2)];
    let pal = palette(c0, c1);
    let (mut aa, mut ab, mut bb) = (0i64, 0i64, 0i64);
    let (mut xa, mut xb) = ([0i64; 3], [0i64; 3]);
    for (rgb, w) in colors {
        let (first, second) = SHARES[nearest(rgb, &pal).0 as usize];
        let w = *w;
        aa += w * first * first;
        ab += w * first * second;
        bb += w * second * second;
        for k in 0..3 {
            xa[k] += w * first * i64::from(rgb[k]);
            xb[k] += w * second * i64::from(rgb[k]);
        }
    }
    let determinant = aa * bb - ab * ab;
    if determinant == 0 {
        return None;
    }
    let end = |near: &[i64; 3], far: &[i64; 3], own: i64| -> i32 {
        to565(std::array::from_fn(|k| {
            rounded_quotient(3 * (near[k] * own - far[k] * ab), determinant).clamp(0, 255) as i32
        }))
    };
    Some((end(&xa, &xb, bb), end(&xb, &xa, aa)))
}

/// Every endpoint pair one step of one channel away, in a fixed order.
fn color_neighbours(c0: i32, c1: i32) -> ([(i32, i32); 12], usize) {
    let mut out = [(0, 0); 12];
    let mut len = 0;
    for which in 0..2 {
        let value = if which == 0 { c0 } else { c1 };
        for (shift, limit) in [(11, 31), (5, 63), (0, 31)] {
            let field = value >> shift & limit;
            for delta in [-1, 1] {
                if (0..=limit).contains(&(field + delta)) {
                    let moved = value + (delta << shift);
                    out[len] = if which == 0 { (moved, c1) } else { (c0, moved) };
                    len += 1;
                }
            }
        }
    }
    (out, len)
}

/// Endpoints with the least weighted error: fit by least squares, then step to better neighbours.
fn search_color(colors: &[Weighted], starts: &[(i32, i32)]) -> (i32, i32) {
    let mut best: Option<(i64, (i32, i32))> = None;
    for &start in starts {
        let (mut ends, mut error) = (start, color_error(colors, start.0, start.1));
        if error == 0 {
            return ends;
        }
        for _ in 0..64 {
            let mut changed = false;
            if let Some(mut fitted) = least_squares_endpoints(colors, ends.0, ends.1) {
                if fitted.0 <= fitted.1 {
                    fitted = (fitted.1, fitted.0);
                }
                if fitted.0 > fitted.1 {
                    let e = color_error(colors, fitted.0, fitted.1);
                    if e < error {
                        (ends, error, changed) = (fitted, e, true);
                    }
                }
            }
            let mut step: Option<(i64, (i32, i32))> = None;
            let (neighbours, count) = color_neighbours(ends.0, ends.1);
            for &n in &neighbours[..count] {
                if n.0 > n.1 {
                    let e = color_error(colors, n.0, n.1);
                    if e < error && step.is_none_or(|(b, _)| e < b) {
                        step = Some((e, n));
                    }
                }
            }
            if let Some((e, n)) = step {
                (ends, error, changed) = (n, e, true);
            }
            if !changed || error == 0 {
                break;
            }
        }
        if error == 0 {
            return ends;
        }
        if best.is_none_or(|(b, _)| error < b) {
            best = Some((error, ends));
        }
    }
    best.unwrap().1
}

fn alpha_levels(a0: i32, a1: i32) -> [i32; 8] {
    let mut levels = [a0, a1, 0, 0, 0, 0, 0, 0];
    if a0 > a1 {
        for i in 1..7 {
            levels[1 + i] = ((7 - i as i32) * a0 + i as i32 * a1) / 7;
        }
    } else {
        for i in 1..5 {
            levels[1 + i] = ((5 - i as i32) * a0 + i as i32 * a1) / 5;
        }
        levels[6] = 0;
        levels[7] = 255;
    }
    levels
}

fn nearest_level(value: i32, levels: &[i32; 8]) -> (usize, i32) {
    let mut best = (0, i32::MAX);
    for (i, v) in levels.iter().enumerate() {
        let d = (value - v).abs();
        if d < best.1 {
            best = (i, d);
        }
    }
    best
}

#[cfg(all(target_arch = "x86_64", target_feature = "sse2"))]
fn alpha_error(counts: &[(i32, i32)], a0: i32, a1: i32) -> u32 {
    use std::arch::x86_64::*;

    unsafe {
        let va0 = _mm_set1_epi16(a0 as i16);
        let va1 = _mm_set1_epi16(a1 as i16);
        let levels = if a0 > a1 {
            let w0 = _mm_setr_epi16(7, 0, 6, 5, 4, 3, 2, 1);
            let w1 = _mm_setr_epi16(0, 7, 1, 2, 3, 4, 5, 6);
            let sum = _mm_add_epi16(_mm_mullo_epi16(va0, w0), _mm_mullo_epi16(va1, w1));
            _mm_mulhi_epu16(sum, _mm_set1_epi16(9363))
        } else {
            let w0 = _mm_setr_epi16(5, 0, 4, 3, 2, 1, 0, 0);
            let w1 = _mm_setr_epi16(0, 5, 1, 2, 3, 4, 0, 0);
            let sum = _mm_add_epi16(_mm_mullo_epi16(va0, w0), _mm_mullo_epi16(va1, w1));
            _mm_or_si128(_mm_mulhi_epu16(sum, _mm_set1_epi16(13108)), _mm_setr_epi16(0, 0, 0, 0, 0, 0, 0, 255))
        };
        let mut total = 0u32;
        for &(v, n) in counts {
            let vv = _mm_set1_epi16(v as i16);
            let diff = _mm_or_si128(_mm_subs_epu16(vv, levels), _mm_subs_epu16(levels, vv));
            let m4 = _mm_min_epi16(diff, _mm_shuffle_epi32(diff, 0b01_00_11_10));
            let m2 = _mm_min_epi16(m4, _mm_shufflelo_epi16(m4, 0b01_00_11_10));
            let m1 = _mm_min_epi16(m2, _mm_shufflelo_epi16(m2, 0b10_11_00_01));
            let d = (_mm_cvtsi128_si32(m1) & 0xFFFF) as u32;
            total += (n as u32) * (d * d);
        }
        total
    }
}

#[cfg(not(all(target_arch = "x86_64", target_feature = "sse2")))]
fn alpha_error(counts: &[(i32, i32)], a0: i32, a1: i32) -> u32 {
    let levels = alpha_levels(a0, a1);
    counts
        .iter()
        .map(|&(v, n)| {
            let d = nearest_level(v, &levels).1 as u32;
            (n as u32) * (d * d)
        })
        .sum()
}

const ALPHA_SIZES: [i32; 5] = [16, 8, 4, 2, 1];
const ALPHA_GRID: [i32; 5] = [0, 64, 128, 192, 255];
const ALPHA_SCORE_MASK: u64 = (1 << 21) - 1;
const ALPHA_HAS_SCORE: u64 = 1 << 21;
const ALPHA_VISITED_SHIFT: u32 = 22;
const ALPHA_GEN_SHIFT: u32 = 27;
const ALPHA_MAX_GEN: u64 = (1 << 37) - 1;
const ALPHA_CACHE_LIMIT: usize = 1 << 15;

/// Reusable per-thread table of generation-stamped alpha scores, visited step bits, and cached block solutions.
struct AlphaScratch {
    table: Vec<u64>,
    gen_id: u64,
    cache: HashMap<[u16; 16], (i32, i32)>,
}

impl AlphaScratch {
    fn new() -> Self {
        Self { table: vec![0; 1 << 16], gen_id: 0, cache: HashMap::new() }
    }

    fn next_gen(&mut self) -> (u64, u64) {
        if self.gen_id >= ALPHA_MAX_GEN {
            self.table.fill(0);
            self.gen_id = 0;
        }
        self.gen_id += 1;
        (self.gen_id, self.gen_id << ALPHA_GEN_SHIFT)
    }

    #[inline(always)]
    fn eval(&mut self, counts: &[(i32, i32)], ends: (i32, i32), gen_id: u64, gen_tag: u64) -> u32 {
        let idx = ((ends.0 as usize) << 8) | (ends.1 as usize);
        let entry = self.table[idx];
        if (entry >> ALPHA_GEN_SHIFT) == gen_id && (entry & ALPHA_HAS_SCORE) != 0 {
            return (entry & ALPHA_SCORE_MASK) as u32;
        }
        let score = alpha_error(counts, ends.0, ends.1);
        let base = if (entry >> ALPHA_GEN_SHIFT) == gen_id { entry } else { gen_tag };
        self.table[idx] = base | ALPHA_HAS_SCORE | u64::from(score);
        score
    }
}

thread_local! {
    static ALPHA_SCRATCH: RefCell<AlphaScratch> = RefCell::new(AlphaScratch::new());
}

/// Alpha endpoints with the least squared error. Two or fewer alphas are exact at (max, min). Otherwise each
/// start (the extremes in either interpolation mode, and a coarse grid of pairs) moves by steps of 16, 8, 4, 2
/// and 1 to its best neighbour, until none is better.
fn search_alpha(counts: &[(i32, i32)], scratch: &mut AlphaScratch) -> (i32, i32) {
    let (low, high) = (counts[0].0, counts[counts.len() - 1].0);
    if counts.len() <= 2 {
        return (high, low);
    }
    let (gen_id, gen_tag) = scratch.next_gen();
    let mut starts = [(0i32, 0i32); 27];
    starts[0] = (high, low);
    starts[1] = (low, high);
    let mut cursor = 2;
    for &x in &ALPHA_GRID {
        for &y in &ALPHA_GRID {
            starts[cursor] = (x, y);
            cursor += 1;
        }
    }
    let mut best: Option<(u32, (i32, i32))> = None;
    'starts: for mut ends in starts {
        for (size_idx, &size) in ALPHA_SIZES.iter().enumerate() {
            let moves = [
                (-size, 0), (size, 0), (0, -size), (0, size),
                (-size, -size), (size, size), (-size, size), (size, -size),
            ];
            let visit_bit = 1u64 << (ALPHA_VISITED_SHIFT + size_idx as u32);
            loop {
                let idx = ((ends.0 as usize) << 8) | (ends.1 as usize);
                let entry = scratch.table[idx];
                if (entry >> ALPHA_GEN_SHIFT) == gen_id {
                    if (entry & visit_bit) != 0 {
                        continue 'starts;
                    }
                    scratch.table[idx] = entry | visit_bit;
                } else {
                    scratch.table[idx] = gen_tag | visit_bit;
                }
                let here = scratch.eval(counts, ends, gen_id, gen_tag);
                if here == 0 {
                    return ends;
                }
                let mut step: Option<(u32, (i32, i32))> = None;
                for (d0, d1) in moves {
                    let n = (ends.0 + d0, ends.1 + d1);
                    if (n.0 | n.1) >= 0 && n.0 <= 255 && n.1 <= 255 {
                        let e = scratch.eval(counts, n, gen_id, gen_tag);
                        if e < here && step.is_none_or(|(b, _)| e < b) {
                            step = Some((e, n));
                        }
                    }
                }
                match step {
                    Some((_, n)) => ends = n,
                    None => break,
                }
            }
        }
        let e = scratch.eval(counts, ends, gen_id, gen_tag);
        if best.is_none_or(|(b, _)| e < b) {
            best = Some((e, ends));
        }
    }
    best.unwrap().1
}

fn encode_block(pixels: &[Pixel; 16], out: &mut Vec<u8>, scratch: &mut AlphaScratch) {
    let mut counts = [(0i32, 0i32); 16];
    let mut counts_len = 0usize;
    for p in pixels {
        let a = p[3];
        if let Some(entry) = counts[..counts_len].iter_mut().find(|(v, _)| *v == a) {
            entry.1 += 1;
        } else {
            counts[counts_len] = (a, 1);
            counts_len += 1;
        }
    }
    counts[..counts_len].sort_unstable();
    let (a0, a1) = if counts_len <= 2 {
        (counts[counts_len - 1].0, counts[0].0)
    } else {
        let mut key = [0u16; 16];
        for (slot, &(v, n)) in key.iter_mut().zip(&counts[..counts_len]) {
            *slot = ((v as u16) << 8) | (n as u16);
        }
        if let Some(&cached) = scratch.cache.get(&key) {
            cached
        } else {
            let found = search_alpha(&counts[..counts_len], scratch);
            if scratch.cache.len() >= ALPHA_CACHE_LIMIT {
                scratch.cache.clear();
            }
            scratch.cache.insert(key, found);
            found
        }
    };
    let levels = alpha_levels(a0, a1);
    let mut alpha_bits: u64 = 0;
    for (n, p) in pixels.iter().enumerate() {
        alpha_bits |= (nearest_level(p[3], &levels).0 as u64) << (n * 3);
    }
    out.push(a0 as u8);
    out.push(a1 as u8);
    out.extend_from_slice(&alpha_bits.to_le_bytes()[..6]);

    let mut colors: [Weighted; 16] = [([0; 3], 0); 16];
    let mut colors_len = 0usize;
    for p in pixels {
        let weight = i64::from(p[3] * p[3]);
        if weight != 0 {
            let rgb = [p[0], p[1], p[2]];
            if let Some(entry) = colors[..colors_len].iter_mut().find(|(c, _)| *c == rgb) {
                entry.1 += weight;
            } else {
                colors[colors_len] = (rgb, weight);
                colors_len += 1;
            }
        }
    }
    let active = &colors[..colors_len];
    let mut ends = endpoints(pixels, 128);
    let lit = endpoints(pixels, 1);
    if lit != ends && color_error(active, lit.0, lit.1) < color_error(active, ends.0, ends.1) {
        ends = lit;
    }
    if !active.is_empty() {
        let low: [i32; 3] = std::array::from_fn(|k| active.iter().map(|(c, _)| c[k]).min().unwrap());
        let high: [i32; 3] = std::array::from_fn(|k| active.iter().map(|(c, _)| c[k]).max().unwrap());
        let (a, b) = (to565(low), to565(high));
        let mut starts = [ends, (0, 0)];
        let mut starts_len = 1;
        if a != b {
            starts[1] = (a.max(b), a.min(b));
            starts_len = 2;
        }
        ends = search_color(active, &starts[..starts_len]);
    }
    let pal = palette(ends.0, ends.1);
    let mut indices = 0u32;
    for (n, p) in pixels.iter().enumerate() {
        indices |= nearest(&[p[0], p[1], p[2]], &pal).0 << (n * 2);
    }
    out.extend_from_slice(&(ends.0 as u16).to_le_bytes());
    out.extend_from_slice(&(ends.1 as u16).to_le_bytes());
    out.extend_from_slice(&indices.to_le_bytes());
}

/// The pixels a base texture shows, and the compressed blocks that show them.
struct Base<'a> {
    decoded: &'a [u8],
    payload: &'a [u8],
    width: usize,
    height: usize,
}

fn encode_dxt5_blocks(rgba: &[u8], width: usize, height: usize, base: Option<Base>) -> Vec<u8> {
    let (bw, bh) = (width.div_ceil(4).max(1), height.div_ceil(4).max(1));
    let mut out = Vec::with_capacity(bw * bh * 16);
    let mut last: Option<([u8; 64], usize)> = None;
    ALPHA_SCRATCH.with(|cell| {
        let mut scratch = cell.borrow_mut();
        for by in 0..bh {
            for bx in 0..bw {
                let mut raw = [0u8; 64];
                for ly in 0..4 {
                    let y = (by * 4 + ly).min(height - 1);
                    for lx in 0..4 {
                        let x = (bx * 4 + lx).min(width - 1);
                        let at = (y * width + x) * 4;
                        raw[(ly * 4 + lx) * 4..][..4].copy_from_slice(&rgba[at..at + 4]);
                    }
                }
                if let Some(b) = &base {
                    if bx < b.width / 4 && by < b.height / 4 {
                        let same = (0..4).all(|ly| {
                            let at = ((by * 4 + ly) * b.width + bx * 4) * 4;
                            b.decoded[at..at + 16] == raw[ly * 16..ly * 16 + 16]
                        });
                        if same {
                            let at = (by * b.width.div_ceil(4) + bx) * 16;
                            out.extend_from_slice(&b.payload[at..at + 16]);
                            continue;
                        }
                    }
                }
                if let Some((prev_raw, at)) = &last {
                    if *prev_raw == raw {
                        let copy: [u8; 16] = out[*at..*at + 16].try_into().unwrap();
                        out.extend_from_slice(&copy);
                        continue;
                    }
                }
                let pixels: [Pixel; 16] = std::array::from_fn(|i| {
                    std::array::from_fn(|k| i32::from(raw[i * 4 + k]))
                });
                let at = out.len();
                encode_block(&pixels, &mut out, &mut scratch);
                last = Some((raw, at));
            }
        }
    });
    out
}

#[pyfunction]
fn dxt5_encode<'py>(
    py: Python<'py>,
    rgba: &[u8],
    width: usize,
    height: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    if width == 0 || height == 0 || rgba.len() != width * height * 4 {
        return Err(PyValueError::new_err("RGBA size does not match the texture geometry"));
    }
    let out = py.detach(|| encode_dxt5_blocks(rgba, width, height, None));
    Ok(PyBytes::new(py, &out))
}

/// Like dxt5_encode, but a block that the base (its decoded RGBA and DXT5 payload) shows the same pixels in keeps its bytes.
#[pyfunction]
#[pyo3(signature = (rgba, width, height, base_decoded, base_payload, base_width, base_height))]
fn dxt5_encode_edit<'py>(
    py: Python<'py>,
    rgba: &[u8],
    width: usize,
    height: usize,
    base_decoded: &[u8],
    base_payload: &[u8],
    base_width: usize,
    base_height: usize,
) -> PyResult<Bound<'py, PyBytes>> {
    let blocks = base_width.div_ceil(4).max(1) * base_height.div_ceil(4).max(1);
    if width == 0 || height == 0 || rgba.len() != width * height * 4 {
        return Err(PyValueError::new_err("RGBA size does not match the texture geometry"));
    }
    if base_decoded.len() != base_width * base_height * 4 || base_payload.len() < blocks * 16 {
        return Err(PyValueError::new_err("base texture does not match its geometry"));
    }
    let base = Base { decoded: base_decoded, payload: base_payload, width: base_width, height: base_height };
    let out = py.detach(|| encode_dxt5_blocks(rgba, width, height, Some(base)));
    Ok(PyBytes::new(py, &out))
}

fn hex_digest(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0xf) as usize] as char);
    }
    out
}

fn sha256_buffer(py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<[u8; 32]> {
    use pyo3::buffer::PyBuffer;
    use sha2::{Digest, Sha256};

    let buffer = PyBuffer::<u8>::get(data)?;
    let len = buffer.len_bytes();
    if len == 0 {
        return Ok(Sha256::digest([]).into());
    }
    if buffer.is_c_contiguous() {
        let bytes = unsafe { std::slice::from_raw_parts(buffer.buf_ptr() as *const u8, len) };
        let digest = if len >= 65_536 {
            py.detach(|| Sha256::digest(bytes))
        } else {
            Sha256::digest(bytes)
        };
        return Ok(digest.into());
    }
    let owned = buffer.to_vec(py)?;
    let digest = if owned.len() >= 65_536 {
        py.detach(|| Sha256::digest(&owned))
    } else {
        Sha256::digest(&owned)
    };
    Ok(digest.into())
}

#[pyfunction]
fn sha256_bytes(py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<String> {
    Ok(hex_digest(&sha256_buffer(py, data)?))
}

#[pyfunction]
fn sha256_digest<'py>(py: Python<'py>, data: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyBytes>> {
    Ok(PyBytes::new(py, &sha256_buffer(py, data)?))
}

#[pyclass]
struct Sha256 {
    inner: sha2::Sha256,
}

#[pymethods]
impl Sha256 {
    #[new]
    fn new() -> Self {
        use sha2::Digest;
        Self { inner: sha2::Sha256::new() }
    }

    fn update(&mut self, py: Python<'_>, data: &Bound<'_, PyAny>) -> PyResult<()> {
        use pyo3::buffer::PyBuffer;
        use sha2::Digest;

        let buffer = PyBuffer::<u8>::get(data)?;
        let len = buffer.len_bytes();
        if len == 0 {
            return Ok(());
        }
        if buffer.is_c_contiguous() {
            let bytes = unsafe { std::slice::from_raw_parts(buffer.buf_ptr() as *const u8, len) };
            if len >= 65_536 {
                py.detach(|| self.inner.update(bytes));
            } else {
                self.inner.update(bytes);
            }
        } else {
            let owned = buffer.to_vec(py)?;
            if owned.len() >= 65_536 {
                py.detach(|| self.inner.update(&owned));
            } else {
                self.inner.update(&owned);
            }
        }
        Ok(())
    }

    fn hexdigest(&self) -> String {
        use sha2::Digest;
        let digest: [u8; 32] = self.inner.clone().finalize().into();
        hex_digest(&digest)
    }

    fn digest<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        use sha2::Digest;
        let digest: [u8; 32] = self.inner.clone().finalize().into();
        PyBytes::new(py, &digest)
    }
}

#[pymodule]
fn wozmod_native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Sha256>()?;
    module.add_function(wrap_pyfunction!(sha256_bytes, module)?)?;
    module.add_function(wrap_pyfunction!(sha256_digest, module)?)?;
    module.add_function(wrap_pyfunction!(lzp2_encode_stream, module)?)?;
    module.add_function(wrap_pyfunction!(lzp2_decode_stream, module)?)?;
    module.add_function(wrap_pyfunction!(dxt5_encode, module)?)?;
    module.add_function(wrap_pyfunction!(dxt5_encode_edit, module)?)?;
    module.add_function(wrap_pyfunction!(align::xcorr_lag, module)?)?;
    module.add_function(wrap_pyfunction!(align::fit_gain, module)?)?;
    module.add_function(wrap_pyfunction!(align::splice_drops, module)?)?;
    module.add_function(wrap_pyfunction!(scenes::frame_peaks, module)?)?;
    module.add_function(wrap_pyfunction!(scenes::difference, module)?)?;
    module.add_function(wrap_pyfunction!(scenes::scaled, module)?)?;
    module.add_function(wrap_pyfunction!(scenes::overlap_add, module)?)?;
    module.add_function(wrap_pyfunction!(separator::separator_spectrum, module)?)?;
    module.add_function(wrap_pyfunction!(separator::separator_voice, module)?)?;
    module.add_function(wrap_pyfunction!(separator::separator_joined, module)?)?;
    module.add_function(wrap_pyfunction!(separator::separator_agreement, module)?)?;
    module.add_function(wrap_pyfunction!(separator::separator_cores, module)?)?;
    #[cfg(feature = "cuda")]
    {
        module.add_function(wrap_pyfunction!(cuda::separator_gpu, module)?)?;
        module.add_class::<cuda::SeparatorCuda>()?;
    }
    module.add_function(wrap_pyfunction!(vulkan::separator_vulkan_devices, module)?)?;
    module.add_function(wrap_pyfunction!(vulkan::separator_shared_memory, module)?)?;
    module.add_class::<vulkan::SeparatorVulkan>()?;
    module.add_class::<separator::SeparatorNetwork>()?;
    module.add_function(wrap_pyfunction!(lips::lip_shapes, module)?)?;
    module.add("LIP_SPEECH_RATE", lips::RATE)?;
    module.add("LIP_SHAPES", lips::SHAPES)?;
    module.add("LIP_UNLABELLED", lips::UNLABELLED)?;
    module.add("PHONES", lips::PHONES)?;
    module.add("PHONE_RATE", speech::RATE)?;
    module.add_function(wrap_pyfunction!(speech::aligned_phones, module)?)?;
    module.add_function(wrap_pyfunction!(speech::heard_phones, module)?)?;
    module.add_function(wrap_pyfunction!(streams::stream_alignments, module)?)?;
    module.add_function(wrap_pyfunction!(pixels::strokes, module)?)?;
    module.add_function(wrap_pyfunction!(pixels::nearest_cuts, module)?)?;
    module.add_function(wrap_pyfunction!(pixels::unglowed, module)?)?;
    module.add_function(wrap_pyfunction!(voice::transcode_voice_clips, module)?)?;
    Ok(())
}

mod voice {
    //! Parallel in-process donor voice transcoding via the pinned libwozmod_voice library.
    //!
    //! Each worker thread calls the single-threaded C entry point in libwozmod_voice on its own clip,
    //! wraps the resulting Ogg Vorbis stream into a KOVS record, and returns its slice without sharing
    //! mutable output state across threads.

    use libloading::Library;
    use pyo3::exceptions::{PyOSError, PyValueError};
    use pyo3::prelude::*;
    use pyo3::types::PyBytes;
    use std::collections::HashMap;
    use std::path::{Path, PathBuf};
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    use std::sync::Mutex;

    const EXPECTED_ABI: i32 = 1;
    const KOVS_HEADER_BYTES: usize = 32;

    type AbiFn = unsafe extern "C" fn() -> i32;
    type InitFn = unsafe extern "C" fn();
    type FreeFn = unsafe extern "C" fn(*mut u8);
    type TranscodeFn = unsafe extern "C" fn(
        *const u8,
        usize,
        i32,
        i32,
        f32,
        *mut *mut u8,
        *mut usize,
    ) -> i32;

    /// Functions of a library, and the library, which must stay loaded as long as they are called.
    struct VoiceLibrary {
        transcode: TranscodeFn,
        free: FreeFn,
        _library: Library,
    }

    static LIBRARIES: Mutex<Option<HashMap<PathBuf, &'static VoiceLibrary>>> = Mutex::new(None);

    fn load_library(path: &Path) -> Result<&'static VoiceLibrary, String> {
        let key = path.canonicalize().unwrap_or_else(|_| path.to_path_buf());
        let mut guard = LIBRARIES.lock().unwrap_or_else(|e| e.into_inner());
        let cache = guard.get_or_insert_with(HashMap::new);
        if let Some(&loaded) = cache.get(&key) {
            return Ok(loaded);
        }

        let lib = unsafe { Library::new(path) }.map_err(|e| format!("cannot load {}: {e}", path.display()))?;
        let (abi, init, transcode, free) = unsafe {
            let abi: AbiFn = *lib
                .get::<AbiFn>(b"wozmod_voice_abi\0")
                .map_err(|e| format!("{} missing wozmod_voice_abi: {e}", path.display()))?;
            let init: InitFn = *lib
                .get::<InitFn>(b"wozmod_voice_init\0")
                .map_err(|e| format!("{} missing wozmod_voice_init: {e}", path.display()))?;
            let transcode: TranscodeFn = *lib
                .get::<TranscodeFn>(b"wozmod_voice_transcode\0")
                .map_err(|e| format!("{} missing wozmod_voice_transcode: {e}", path.display()))?;
            let free: FreeFn = *lib
                .get::<FreeFn>(b"wozmod_voice_free\0")
                .map_err(|e| format!("{} missing wozmod_voice_free: {e}", path.display()))?;
            (abi, init, transcode, free)
        };

        let found_abi = unsafe { abi() };
        if found_abi != EXPECTED_ABI {
            return Err(format!(
                "{} reports ABI {found_abi}, expected {EXPECTED_ABI}",
                path.display()
            ));
        }

        unsafe { init() };
        let entry: &'static VoiceLibrary = Box::leak(Box::new(VoiceLibrary { transcode, free, _library: lib }));
        cache.insert(key, entry);
        Ok(entry)
    }

    fn wrap_kovs(ogg: &[u8]) -> Result<Vec<u8>, String> {
        let stream_len = u32::try_from(ogg.len()).map_err(|_| "encoded Ogg stream exceeds 4 GiB".to_string())?;
        let mut record = Vec::with_capacity(KOVS_HEADER_BYTES + ogg.len());
        record.extend_from_slice(b"KOVS");
        record.extend_from_slice(&stream_len.to_le_bytes());
        record.extend_from_slice(&0i32.to_le_bytes());
        record.extend_from_slice(&[0u8; 20]);
        record.extend_from_slice(ogg);
        let prefix = ogg.len().min(256);
        for (pos, byte) in record[KOVS_HEADER_BYTES..KOVS_HEADER_BYTES + prefix].iter_mut().enumerate() {
            *byte ^= pos as u8;
        }
        Ok(record)
    }

    fn transcode_one(
        lib: &VoiceLibrary,
        riff: &[u8],
        trim_start: i32,
        trim_end: i32,
        quality: f32,
    ) -> Result<Vec<u8>, String> {
        let mut out_ptr: *mut u8 = std::ptr::null_mut();
        let mut out_len: usize = 0;
        let rc = unsafe {
            (lib.transcode)(
                riff.as_ptr(),
                riff.len(),
                trim_start,
                trim_end,
                quality,
                &mut out_ptr,
                &mut out_len,
            )
        };
        if rc != 0 || out_ptr.is_null() {
            if !out_ptr.is_null() {
                unsafe { (lib.free)(out_ptr) };
            }
            return Err(format!("voice transcode failed (code {rc})"));
        }
        let result = {
            let ogg = unsafe { std::slice::from_raw_parts(out_ptr, out_len) };
            wrap_kovs(ogg)
        };
        unsafe { (lib.free)(out_ptr) };
        result
    }

    /// Transcode a batch of `(riff_bytes, trim_start, trim_end)` donor voice clips to KOVS records
    /// of 48 kHz mono Ogg Vorbis across `jobs` threads, returning records in input order.
    #[pyfunction]
    pub fn transcode_voice_clips<'py>(
        py: Python<'py>,
        library: &str,
        clips: Vec<(Vec<u8>, i32, i32)>,
        quality: f32,
        jobs: usize,
    ) -> PyResult<Vec<Bound<'py, PyBytes>>> {
        if jobs == 0 {
            return Err(PyValueError::new_err("jobs must be 1 or more"));
        }
        let lib = load_library(Path::new(library)).map_err(PyOSError::new_err)?;
        if clips.is_empty() {
            return Ok(Vec::new());
        }

        let records = py
            .detach(|| -> Result<Vec<Vec<u8>>, String> {
                let count = clips.len();
                let workers = jobs.min(count);
                let next = AtomicUsize::new(0);
                let failed = AtomicBool::new(false);

                let parts: Vec<Result<Vec<(usize, Vec<u8>)>, (usize, String)>> = std::thread::scope(|scope| {
                    let mut handles = Vec::with_capacity(workers);
                    for _ in 0..workers {
                        handles.push(scope.spawn(|| {
                            let mut local = Vec::new();
                            loop {
                                if failed.load(Ordering::Relaxed) {
                                    break;
                                }
                                let idx = next.fetch_add(1, Ordering::Relaxed);
                                if idx >= count {
                                    break;
                                }
                                let (ref riff, trim_start, trim_end) = clips[idx];
                                match transcode_one(lib, riff, trim_start, trim_end, quality) {
                                    Ok(record) => local.push((idx, record)),
                                    Err(err) => {
                                        failed.store(true, Ordering::Relaxed);
                                        return Err((idx, err));
                                    }
                                }
                            }
                            Ok(local)
                        }));
                    }
                    handles
                        .into_iter()
                        .map(|h| h.join().unwrap_or_else(|_| Err((usize::MAX, "worker panicked".to_string()))))
                        .collect()
                });

                let mut first_error: Option<(usize, String)> = None;
                let mut ordered: Vec<Option<Vec<u8>>> = vec![None; count];
                for part in parts {
                    match part {
                        Ok(items) => {
                            for (idx, record) in items {
                                ordered[idx] = Some(record);
                            }
                        }
                        Err((idx, msg)) => {
                            if first_error.as_ref().is_none_or(|(best, _)| idx < *best) {
                                first_error = Some((idx, msg));
                            }
                        }
                    }
                }
                if let Some((idx, msg)) = first_error {
                    return Err(format!("clip {idx}: {msg}"));
                }
                Ok(ordered.into_iter().map(|slot| slot.expect("every clip transcoded")).collect())
            })
            .map_err(PyValueError::new_err)?;

        Ok(records.into_iter().map(|rec| PyBytes::new(py, &rec)).collect())
    }
}
