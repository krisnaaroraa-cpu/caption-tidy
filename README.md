# caption-tidy

Machine-made captions are laid out badly. One cue is a single line 93 characters
wide, another is three lines, one is held for nine seconds, and one flashes for
0.4 s. Every editor fixes that by hand before burning the captions in.

`caption-tidy` does that part on the file, offline, without changing a word.

```
python3 caption_tidy.py messy.srt -o tidy.srt
```

No dependencies, no account, no upload. One Python file.

## What it does

- Wraps every cue into at most two lines of 42 characters, balanced as evenly as
  the words allow.
- Splits a cue whose text cannot fit two lines into two cues, sharing its time by
  character count.
- Splits a cue held longer than 7 seconds.
- Cuts overlaps: the earlier cue gives way to the next one.
- Lifts a cue shorter than 1 second into the gap that follows it, when there is one.
- Gives a cue that reads too fast extra time from the gap that follows it.
- Drops empty cues.

## What it does not do

- No transcription and no translation. It reads the text you already have.
- It never changes, adds or removes a word. The words come out in the same order
  they went in.
- It does not invent time. A cue that still reads faster than 17 characters per
  second after it has taken every available millisecond is **reported, not
  hidden** - the only real fixes left are fewer words or a retime against the audio.
- SRT only, not VTT or ASS.

## Worked example

`examples/messy.srt` is a real-shaped bad file: 6 cues, one 93-character line, one
three-line cue, one 9-second hold, one 0.4-second flash, one overlap, one empty cue.

```
$ python3 caption_tidy.py examples/messy.srt --check
00:00:00,000  line is 93 chars (max 42)
00:00:00,000  reads at 22.1 chars/sec (max 17) - needs fewer words or a retime
00:00:04,300  0.40s long (min 1.0s) - no gap to grow into
00:00:05,000  line is 108 chars (max 42)
00:00:05,000  9.00s long (max 7.0s)
00:00:05,000  overlaps the next cue
00:00:15,000  3 lines (max 2)
00:00:15,000  reads at 21.0 chars/sec (max 17) - needs fewer words or a retime
6 cue(s), 8 problem(s)
```

`--check` writes nothing and exits 1, so it can sit in a build step.

```
$ python3 caption_tidy.py examples/messy.srt -o tidy.srt
still  00:00:05,000  reads at 27.2 chars/sec (max 17) - needs fewer words or a retime
still  00:00:06,841  reads at 27.2 chars/sec (max 17) - needs fewer words or a retime
6 cue(s) in, 8 out - 2 wrapped into two cues, 0 long holds split, 1 overlaps cut, 0 short cues lifted, 1 fast cues given gap time, 1 empty dropped
8 problem(s) before, 5 after -> tidy.srt
```

Four of the five that are left are reading speed - no gap to take time from, and no
word removed. The fifth is the 0.4-second cue with nothing after it to grow into.
That is the tool being straight with you rather than shrinking the font.

A cue before and after:

```
before
00:00:00,000 --> 00:00:04,200
so here is the thing about cutting a reel on a phone that nobody tells you when you start out

after
00:00:00,000 --> 00:00:02,100
so here is the thing
about cutting a reel on a

00:00:02,100 --> 00:00:04,200
phone that nobody tells
you when you start out
```

`examples/tidy.srt` is the full output of that command. Running the tool on it again
changes nothing.

## Options

| flag | default | what it does |
|---|---|---|
| `-o, --out` | `<input>.tidy.srt` | where to write |
| `--check` | off | report only, write nothing, exit 1 on problems |
| `--max-line` | 42 | characters per line |
| `--max-cps` | 17 | characters per second |
| `--min-dur` | 1.0 | shortest cue, in seconds |
| `--max-dur` | 7.0 | longest cue, in seconds |
| `--drop-tags` | off | remove `[music]` and `(laughs)` style tags |
| `--sentence-case` | off | lowercase cues written in full capitals - this lowercases names too, so it is off by default |
| `--quiet` | off | summary line only |

## Exit codes

- `0` - tidied (or, with `--check`, nothing to report)
- `1` - `--check` found problems
- `2` - the file could not be read or held no cues

## Requirements

Python 3.8 or newer. Standard library only.

## License

MIT.
