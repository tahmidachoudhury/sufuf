# Test footage: the shooting script

The footage for #5, which the accuracy test in #16 runs on. Follow it step by step: about 20 minutes to film and 20 to count. Five people: four walkers (A, B, C, D) and one person (E) who runs the camera and keeps the tally.

The settings below come from how the engine counts: it needs to see each person clearly on both sides of the line for at least 3 frames (`counting.min_frames`), it detects whole people best seen from the front and above at an angle (YOLOv8n was trained on everyday photos, not top-down views), and the counting line must stay in the same place in every frame.

## 1. Consent and privacy

- Only teammates who agree appear. Film a door where nobody else passes, and delete any clip a stranger walks into, on the phone too.
- The clips never go in this repository (git ignores video files). Put them in the team's shared drive and add the link at the bottom of this page.

## 2. The phone

- **Settings:** 1080p at 30 fps. Turn off video stabilisation (it shifts the picture, so the line would move), HDR video, slow motion and any filter. Airplane mode, so no call or notification interrupts a clip. Battery above 50% and 2 GB free.
- **Lock exposure and focus** on the doorway before each clip (press and hold on the door until "AE/AF lock" appears, or the equivalent on Android). Without it the picture brightens and darkens as people pass, and detection drops.
- **Position:** above the door and slightly in front of it, about 2 to 2.5 m up, looking down at roughly 45 degrees, in landscape. Not straight down: from directly above, people look like heads and shoulders and the detector misses them. Tape it to the frame, a shelf or a tripod. Never hand-held.
- **Framing:** the whole width of the doorway, plus at least 1.5 m of floor on each side of the threshold, so everyone is seen for several steps before and after the line. Heads must stay in the picture all the way through.
- **Do not touch the phone between clips.** One counting line then fits every clip.

## 3. Before the first clip

1. Decide which side is inside (the masjid side), and write it down. Walking towards it is an `in`.
2. Check the light: the doorway evenly lit, no window or strong light straight behind the walkers (except in clip 6).
3. Walkers: ordinary clothes, not all the same colour, nothing that hides the body (no big umbrella or open coat flapping).
4. Do a 10 second test clip, play it back on the phone and check that a person is in full view on both sides of the doorway. Delete it.

## 4. Each clip

- E starts recording, says the clip's name out loud, and waits 3 seconds with the doorway empty. The first frame is used to draw the line, so it must show the empty doorway.
- Walkers start out of view, about 3 m from the door, and walk at a normal pace through the middle of the doorway, all the way until they are out of view again.
- Wait 2 seconds between passes, unless the clip says otherwise.
- At the end, 3 seconds with the doorway empty, then E stops recording.
- E ticks each `in` and each `out` on paper as they happen.

## 5. The six clips

| Clip | Who | What happens | Planned counts |
|---|---|---|---|
| `01-single.mp4` | A | A walks in, waits out of view for 2 s, walks out. Five times. | 5 in, 5 out |
| `02-side-by-side.mp4` | A, B | A and B walk in side by side, shoulders almost touching, then out together. Four times. | 8 in, 8 out |
| `03-stop-and-turn.mp4` | A, B | Three times: A walks up, stops on the threshold for 3 s, then goes in. Three times: B steps onto the threshold and turns back without going through. | 3 in, 0 out |
| `04-two-way.mp4` | A, B | A walks in while B walks out at the same moment, so they pass each other in the doorway. Four times, swapping who goes in. | 4 in, 4 out |
| `05-rush.mp4` | A, B, C, D | All four walk in one after another, about one step apart, like the minutes before Jumu'ah. Wait 5 s, then all four walk out the same way. Twice. | 8 in, 8 out |
| `06-backlit.mp4` | A | Like clip 1, with the doorway against a bright window or the outside (or turn the walkers' route round). Four times. | 4 in, 4 out |

The planned counts are the plan. What counts is what really happened: if someone stumbles, turns back by mistake or walks past the edge of the view, note it and keep going.

## 6. Counting

1. Copy the clips to a laptop by cable or AirDrop. Not through WhatsApp: it compresses the video and the result would no longer match the camera.
2. Two people recount each clip on their own, at half speed (VLC: `[` slows down), ticking every crossing of the threshold.
3. If the two counts differ, watch that moment together and agree.
4. Write the final numbers in `ground_truth.csv`, next to the clips, with a note for anything unusual:

```
clip,in_count,out_count,notes
01-single.mp4,5,5,
02-side-by-side.mp4,8,8,
03-stop-and-turn.mp4,3,0,one turn-back stepped over the line and back
04-two-way.mp4,4,4,
05-rush.mp4,8,8,
06-backlit.mp4,4,4,
```

## 7. Running the accuracy test

1. Draw the counting line once, on the first clip. Copy `engine/config.yaml` to `clips/01-single.yaml`, set its `source` to `clips/01-single.mp4`, and run `python -m engine --config clips/01-single.yaml --calibrate`. Click the two ends of the threshold, across the full width of the doorway, then press L or R for the inside side.
2. The phone did not move, so the same line fits every clip: copy that `counting_line` block into `clips/<clip>.yaml` for each clip. Since #57, a clip's YAML only needs that block.
3. Run:

```
python -m engine.accuracy --clips clips --markdown docs/accuracy.md
```

It prints the predicted and true counts for each clip and writes the table for #16. It fails when a clip's net count, or its number of crossings, is more than 10% off, or the overall net error is more than 5%. When a clip misses, play it with `python -m engine --config clips/<clip>.yaml --debug` to see where the tracks break.

## Where the clips are

Shared drive: (add the link here)

Licence: filmed by the team, with everyone's agreement, for testing only. Not for publication.
