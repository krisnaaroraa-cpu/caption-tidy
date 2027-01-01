#!/usr/bin/env python3
"""caption-tidy - make machine-made captions readable.

It fixes what a machine can fix without touching the audio:

  * wraps every cue into at most two lines of max_line characters
  * splits a cue whose text cannot fit in two lines into two cues
  * splits a cue held longer than max_dur
  * cuts overlaps between neighbouring cues
  * lifts a too-short cue into the gap that follows it
  * gives a fast cue more time from the gap that follows it
  * drops empty cues

It does not invent time and it does not change a word. A cue that still reads
too fast after that is reported, because the only fixes left are fewer words or
a real retime against the audio.

    python3 caption_tidy.py messy.srt -o tidy.srt
    python3 caption_tidy.py messy.srt --check        # report only, exit 1 on problems

No dependencies, no upload, no account. One file.
"""

import argparse
import re
import sys

TS = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
TAG = re.compile(r"(\[[^\]]*\]|\([^)]*\)|♪+|♫+)")

DEFAULTS = {"max_line": 42, "max_cps": 17.0, "min_dur": 1.0, "max_dur": 7.0}
GAP_KEEP = 60  # ms left between a cue and the next one


def to_ms(h, m, s, f):
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(f.ljust(3, "0")[:3])


def stamp(total):
    total = max(total, 0)
    h, rem = divmod(total, 3600000)
    m, rem = divmod(rem, 60000)
    s, frac = divmod(rem, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, frac)


def parse(text):
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues, empty = [], 0
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln for ln in block.split("\n") if ln.strip()]
        at = next((i for i, ln in enumerate(lines) if TS.search(ln)), None)
        if at is None:
            continue
        m = TS.search(lines[at])
        start, end = to_ms(*m.group(1, 2, 3, 4)), to_ms(*m.group(5, 6, 7, 8))
        body = "\n".join(re.sub(r"\s+", " ", ln).strip() for ln in lines[at + 1:] if ln.strip())
        if not body:
            empty += 1
            continue
        cues.append([start, end, body])
    cues.sort(key=lambda c: (c[0], c[1]))
    return cues, empty


def wrap(text, max_line):
    """One or two balanced lines, or None when the text needs a third."""
    text = " ".join(text.split())
    words = text.split(" ")
    if len(text) <= max_line:
        return [text]
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        if len(a) <= max_line and len(b) <= max_line:
            score = max(len(a), len(b))
            if best is None or score < best[0]:
                best = (score, [a, b])
    return best[1] if best else None


def chunks_for(text, max_line):
    """Word groups that each fit in two lines at max_line."""
    words = text.split(" ")
    out, cur = [], []
    for w in words:
        trial = cur + [w]
        if cur and wrap(" ".join(trial), max_line) is None:
            out.append(" ".join(cur))
            cur = [w]
        else:
            cur = trial
    if cur:
        out.append(" ".join(cur))
    return out


def word_groups(text, max_line, k):
    """Split text into k groups of words; every group still fits two lines."""
    if k <= 1:
        return [text]
    words = text.split(" ")
    total = len(text)
    groups, cur = [], []
    for w in words:
        trial = cur + [w]
        target = total * (len(groups) + 1) / k
        fits = wrap(" ".join(trial), max_line) is not None
        if cur and (not fits or (len(" ".join(trial)) > target and len(groups) < k - 1)):
            groups.append(" ".join(cur))
            cur = [w]
        else:
            cur = trial
    if cur:
        groups.append(" ".join(cur))
    return groups


def cps(text, start, end):
    return len(" ".join(text.split())) / max((end - start) / 1000.0, 0.001)


def tidy(cues, cfg):
    stats = {"in": len(cues), "split_lines": 0, "split_hold": 0, "overlaps": 0,
             "lifted": 0, "given_time": 0}
    work = [list(c) for c in cues]

    # 1. no overlaps: the earlier cue gives way
    for i in range(len(work) - 1):
        if work[i][1] > work[i + 1][0]:
            work[i][1] = max(work[i + 1][0] - GAP_KEEP, work[i][0] + 1)
            stats["overlaps"] += 1

    # 2. every cue becomes as many cues as its text and its hold need
    out = []
    for start, end, text in work:
        text = " ".join(text.split())
        dur = (end - start) / 1000.0
        k = max(len(chunks_for(text, cfg["max_line"])),
                int(-(-dur // cfg["max_dur"])), 1)
        if k == 1:
            out.append([start, end, "\n".join(wrap(text, cfg["max_line"]) or [text])])
            continue
        groups = word_groups(text, cfg["max_line"], k)
        if len(chunks_for(text, cfg["max_line"])) > 1:
            stats["split_lines"] += 1
        else:
            stats["split_hold"] += 1
        span, cursor = end - start, start
        total = sum(len(g) for g in groups) or 1
        for i, g in enumerate(groups):
            piece_end = end if i == len(groups) - 1 else cursor + max(int(span * len(g) / total), 1)
            out.append([cursor, piece_end, "\n".join(wrap(g, cfg["max_line"]) or [g])])
            cursor = piece_end
    work = out

    # 3. a short or fast cue takes time from the gap that follows it
    for i, cue in enumerate(work):
        nxt = work[i + 1][0] - GAP_KEEP if i + 1 < len(work) else None
        want, flag = cue[1], None
        if cps(cue[2], cue[0], cue[1]) > cfg["max_cps"]:
            needed = int(len(cue[2].replace("\n", " ")) / cfg["max_cps"] * 1000)
            want = max(want, cue[0] + min(needed, int(cfg["max_dur"] * 1000)))
            flag = "given_time"
        if (cue[1] - cue[0]) / 1000.0 < cfg["min_dur"]:
            want = max(want, cue[0] + int(cfg["min_dur"] * 1000))
            flag = flag or "lifted"
        if flag and want > cue[1] and (nxt is None or want <= nxt):
            cue[1] = want
            stats[flag] += 1
    return work, stats


def problems(cues, cfg):
    found = []
    for i, (start, end, text) in enumerate(cues):
        lines = text.split("\n")
        if len(lines) > 2:
            found.append((start, "%d lines (max 2)" % len(lines)))
        for ln in lines:
            if len(ln) > cfg["max_line"]:
                found.append((start, "line is %d chars (max %d)" % (len(ln), cfg["max_line"])))
        rate = cps(text, start, end)
        if rate > cfg["max_cps"] + 0.05:
            found.append((start, "reads at %.1f chars/sec (max %.0f) - needs fewer words or a retime"
                          % (rate, cfg["max_cps"])))
        dur = (end - start) / 1000.0
        if dur < cfg["min_dur"] - 0.005:
            found.append((start, "%.2fs long (min %.1fs) - no gap to grow into" % (dur, cfg["min_dur"])))
        if dur > cfg["max_dur"] + 0.005:
            found.append((start, "%.2fs long (max %.1fs)" % (dur, cfg["max_dur"])))
        if end <= start:
            found.append((start, "ends before it starts"))
        if i + 1 < len(cues) and end > cues[i + 1][0]:
            found.append((start, "overlaps the next cue"))
    return found


def write_srt(cues, path):
    blocks = ["%d\n%s --> %s\n%s" % (i, stamp(start), stamp(end), text)
              for i, (start, end, text) in enumerate(cues, 1)]
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n\n".join(blocks) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="caption_tidy.py",
        description="Wrap, split and space captions without changing a word.")
    ap.add_argument("input", help="input .srt file")
    ap.add_argument("-o", "--out", help="output file (default: <input>.tidy.srt)")
    ap.add_argument("--check", action="store_true", help="report problems only, write nothing, exit 1 if any")
    ap.add_argument("--max-line", type=int, default=DEFAULTS["max_line"], help="characters per line (default 42)")
    ap.add_argument("--max-cps", type=float, default=DEFAULTS["max_cps"], help="characters per second (default 17)")
    ap.add_argument("--min-dur", type=float, default=DEFAULTS["min_dur"], help="seconds per cue, minimum (default 1.0)")
    ap.add_argument("--max-dur", type=float, default=DEFAULTS["max_dur"], help="seconds per cue, maximum (default 7.0)")
    ap.add_argument("--drop-tags", action="store_true", help="remove [music] and (laughs) style tags")
    ap.add_argument("--sentence-case", action="store_true",
                    help="lowercase cues written in full capitals (this does lowercase names)")
    ap.add_argument("--quiet", action="store_true", help="summary line only")
    args = ap.parse_args(argv)

    cfg = {"max_line": args.max_line, "max_cps": args.max_cps,
           "min_dur": args.min_dur, "max_dur": args.max_dur}

    try:
        with open(args.input, encoding="utf-8-sig") as fh:
            raw = fh.read()
    except OSError as exc:
        print("cannot read %s: %s" % (args.input, exc), file=sys.stderr)
        return 2

    cues, empty = parse(raw)
    if not cues:
        print("no cues found in %s - is it a .srt file?" % args.input, file=sys.stderr)
        return 2

    if args.drop_tags:
        cues = [[s, e, re.sub(r"\s+", " ", TAG.sub(" ", t)).strip()] for s, e, t in cues]
        cues = [c for c in cues if c[2]]
    if args.sentence_case:
        def sentence(t):
            if t.upper() != t:
                return t
            return re.sub(r"(^|[.!?]\s+)([a-z])",
                          lambda m: m.group(1) + m.group(2).upper(), t.lower())
        cues = [[s, e, sentence(t)] for s, e, t in cues]

    before = problems(cues, cfg)
    if args.check:
        if not args.quiet:
            for start, what in before:
                print("%s  %s" % (stamp(start), what))
        print("%d cue(s), %d problem(s)" % (len(cues), len(before)))
        return 1 if before else 0

    fixed, stats = tidy(cues, cfg)
    after = problems(fixed, cfg)
    out = args.out or re.sub(r"\.srt$", "", args.input) + ".tidy.srt"
    write_srt(fixed, out)

    if not args.quiet:
        for start, what in before:
            print("was    %s  %s" % (stamp(start), what))
        for start, what in after:
            print("still  %s  %s" % (stamp(start), what))
    print("%d cue(s) in, %d out - %d wrapped into two cues, %d long holds split, "
          "%d overlaps cut, %d short cues lifted, %d fast cues given gap time, %d empty dropped"
          % (stats["in"], len(fixed), stats["split_lines"], stats["split_hold"],
             stats["overlaps"], stats["lifted"], stats["given_time"], empty))
    print("%d problem(s) before, %d after -> %s" % (len(before), len(after), out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
