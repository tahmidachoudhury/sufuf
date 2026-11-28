# Doorway reference line results

**TL;DR:** Use manual calibration. Automatic door-frame detection (Canny plus probabilistic Hough) gave a usable counting line in only 7 of 15 test cases, and only on flat, front-on doorways with a strong frame. It also "found" doors in a close-up with no doorway. Manual calibration takes three clicks and puts the line where the operator wants it, so it is the reliable choice for the hackathon. The line is saved as normalised JSON, specified below.

## How to run

```
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python doorline.py auto              # automatic detection on the sample images
.venv/bin/python doorline.py calibrate SOURCE  # manual: SOURCE is an image, a video or a camera index such as 0
```

`auto` downloads the sample images into `data/` (gitignored) and writes the screenshots in `screenshots/`. `calibrate` shows the first frame, takes three clicks and writes `line.json`.

## Automatic detection

`find_door` in `doorline.py` resizes to 640 wide, converts to grey, blurs, runs Canny (50, 150), then `HoughLinesP`. It keeps near-vertical segments (within 8 degrees, at least 20% of the frame height) and near-horizontal ones. It merges verticals within 12 px into uprights. It picks the pair of uprights 15% to 90% of the frame width apart with the longest edges, with a bonus for a horizontal lintel near their tops. The counting line runs between the two uprights at half their height.

I tested 5 doorway photos and 1 close-up of a door panel with no doorway (negative case). Each ran three ways: as taken, dimmed to 35% brightness, and warped to simulate a camera mounted to one side. In the screenshots, blue is the chosen uprights, red the lintel, green the counting line, and grey every Hough segment.

| Scene | As taken | Dim | Angled |
|---|---|---|---|
| `hallway`: modern fire doors, seen at an angle | wrong (image edge and wall corner) | nothing found | nothing found |
| `mosque-door`: ornate front-on mosque doorway | usable (outer tile frame, not the door) | usable | usable |
| `house-front`: stone porch with a blue door | wrong (line above the door) | right | wrong (left upright on the wall) |
| `bank-entrance`: front-on bronze doors in a deep frame | usable (outer frame) | usable | usable |
| `warehouse-doorway`: corridor with a small doorway on the right | wrong | wrong | wrong |
| `mosque-exterior`: door panel close-up, no doorway (should find nothing) | false door | correct, nothing | false door |

"Usable" means the green line crosses the whole opening, even if it sits on the outer frame rather than the door. Results: 7 usable out of 15 doorway cases, 6 wrong and 2 with nothing found, plus 2 false doors in the 3 negative cases. The first run used a stricter minimum upright length (30% of the frame height) and got about 3 usable. I loosened it once and stopped, because tuning to six photos would overfit.

What goes wrong:

- It picks the strongest long verticals, and a door frame is often not one of them. Image edges, wall corners, decorative panels and the far end of a corridor win over the door frame.
- A doorway seen at an angle, or one that fills only part of the frame, has short or slanted edges and gets dropped.
- Dim light cuts the edge count sharply (for example 211 segments down to 12), so the same scene gives different results in different light.
- A real door camera will often be mounted above or beside the door looking down, so the frame may not look like two verticals and a lintel. The test photos were all at eye level, so this is untested but likely worse.

These are still photos, not clips. #5's footage was not available, so dimming and warping simulated lighting and angle changes. None of the photos shows people.

## Manual calibration

`doorline.py calibrate SOURCE` shows the first frame and asks for three clicks:

1. one end of the counting line
2. the other end
3. anywhere on the inside of the masjid

Esc cancels. The script then writes `line.json`. I tested the calibration logic (`make_config`, `side_of`) by calling it directly. It gives the same config for the same line clicked at 640x480 and at 320x240, and it reads frames from both an image and a video. I did not test the click window, because the test machine is a headless VM. It uses plain `cv2.imshow` and `setMouseCallback`, so try it on a desktop.

## Recommendation

Use manual calibration for the hackathon. The camera is fixed, so it is a one-off step per install, and a wrong line silently ruins every count. A hybrid (auto suggests, operator adjusts) is not worth building, since the operator would correct the suggestion about half the time. Revisit it only if we need zero-touch installs.

## Config format

```json
{"line": [[0.1562, 0.5], [0.8438, 0.5]], "inside": "right"}
```

- `line`: the two clicked points as `[x, y]`, each divided by the frame width and height. The origin is top left, values run from 0 to 1 and are rounded to 4 decimal places, so the line survives a change of resolution. Multiply by the current frame size to use it.
- `inside`: `"left"` or `"right"`. This is the side of the masjid interior as you look along the line from point 1 to point 2 on screen, with y pointing down. It is the sign of the cross product, which `side_of(line, point)` in `doorline.py` returns. The engine must call that function and not work it out by hand. In the example, the line runs left to right and the inside is below it. Warning: for a line drawn top to bottom, the screen-right side counts as `"left"`.
- Counting: a track whose `side_of` result changes from the outside side to `inside` is an entry. The reverse is an exit.

The file is per install. It is gitignored here and must stay out of version control in the engine too.

## Image sources and licences

The screenshots are derived from these Wikimedia Commons photos. The originals are downloaded at run time, not committed.

- `hallway`: "Hallway doors on third floor of a building at St. Petersburg College Clearwater Campus, Florida, US, on 19 August 2019" by MatthewHoobin, CC0.
- `mosque-door`: "Kuwait City Grand Mosque Interior Amir's Entrance Area Door" by Zairon, CC BY 4.0.
- `house-front`: "Front Entrance to Headmaster's House, Winchester College" by Tim Sheerman-Chase, CC BY 4.0.
- `bank-entrance`: "Main entrance door, U.S. National Bank Building, Portland, OR 2025-04-02" by Schwerdf, CC BY 4.0.
- `warehouse-doorway`: "Interior view of unoccupied space; showing open doorway to adjacent room ... Ellsworth Air Force Base, Warehouse" (Historic American Buildings Survey, HABS SD-21-U-5), public domain.
- `mosque-exterior`: "Doha Al Qubaib Mosque Exterior Door 5" by Zairon, CC BY 4.0.

The screenshots add annotations to the CC BY images and are shared under the same terms with the attribution above.
