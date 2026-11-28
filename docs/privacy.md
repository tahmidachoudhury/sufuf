# Privacy

Sufuf counts people. It does not record them, recognise them or follow them. This page says what the system processes, what it keeps, what it sends, and what a masjid needs to do before switching it on. It is written for masjid committees and volunteers as much as for developers.

This is not legal advice. It summarises the Information Commissioner's Office (ICO) guidance as read on 28 November 2026; the ICO notes that its video surveillance guidance is under review following the Data (Use and Access) Act. A masjid should confirm its own position before going live.

## What happens to the camera image

1. The camera at the entrance sends frames to the counting engine, which runs on a device inside the masjid.
2. The engine looks for people in each frame and notices when someone crosses the doorway line, and in which direction.
3. The frame is then thrown away. It is never written to disk and never sent over the network.

Even though nothing is recorded, looking at live video of people is still processing personal data in the eyes of the ICO ("Collecting or viewing data in real time on a screen also qualifies as processing"). Sufuf is designed to keep that processing as small and as short as possible, not to pretend it does not happen.

## What is kept and sent

Only counting events leave the engine: a timestamp, a direction (in or out), the masjid and camera they belong to, and an event id. The event id is a random session id and a running number, so the API can recognise a resent event; it carries no track number and nothing about the person. The API turns these events into a live count.

| Data | Kept? | Sent? |
| --- | --- | --- |
| Camera frames | No, discarded after counting | Never |
| Faces, clothing, height or any other description of a person | Never produced | Never |
| Identity of a person | Never produced | Never |
| Short-lived track numbers used to follow a person across a few frames | Only in memory, while the person is in view, and on the local debug window | Never |
| Crossing events (time, direction, masjid, camera, event id) | Yes, in the API's database | Yes, to the API |
| Live count and capacity | Yes | Yes, to the status page |
| Attendance history: entries, exits and peak per hour or per day | Worked out from the crossing events | Yes, public, never finer than one hour |

## What Sufuf never does

- No recording of video or still images.
- No facial recognition and no biometric identification. The ICO defines facial recognition as identifying or recognising "a person from a digital facial image"; Sufuf does neither, and does not categorise people.
- No estimate of age, gender, ethnicity or any other characteristic.
- No sharing of anything but counts.

## Debug mode

During development and the hackathon demo, a debug window shows what the engine sees: the doorway line, the people it detects and the running counts.

- It is off by default and has to be switched on explicitly (`--debug`).
- It is local only: the image is shown on the device's own screen and is never sent anywhere.
- It is private by default, so it can be projected: nothing from the camera is shown. The window is a plain background with each detected person drawn as a solid box (a silhouette), the doorway line, the tracks and the counts. Someone the detector misses is simply not drawn. Only `--raw` and `--calibrate` show the real image.
- `--raw` shows the camera image itself, to set the engine up on your own screen. It warns in the log and must never be projected.
- Calibration (`--calibrate`) shows one raw frame to the operator, on the device's own screen, warns in the log, and saves only the line. It cannot be combined with `--debug`.
- No footage of real worshippers is committed to this repository (see CLAUDE.md), and git ignores the usual video formats (`.mp4`, `.avi`, `.mov`, `.mkv`, `.m4v`, `.webm`, `.3gp`).

## The phone as the camera

For the demo a phone streams its camera to the engine over the local network (#19), as plain HTTP. Anyone on the same network who knows the address could open that stream, so the laptop joins the phone's own hotspot and is the only device on it. If the camera app offers a password, set one: the engine keeps it out of its own logs: a stream is only ever logged as its scheme, host and port, since cameras put passwords in the address (`user:password@`), the query (`?pwd=`) or the path. It opens streams with FFmpeg only, because OpenCV's other backends print the full address when they fail, but FFmpeg's own warnings may still show the address, and so would OpenCV with `OPENCV_VIDEOIO_DEBUG` set, so do not project the engine's terminal.

## Code review

Checked on 28 November 2026, and kept as a test (`engine/tests/test_privacy.py`):

- No frame is written to disk: the engine has no image or video writer.
- No frame is sent: the engine's only network client is the event sender, which sends the fields in the table above. `detector.model` must be a weights file on the device or the bare name of official weights (`yolov8n.pt`), because ultralytics would send every frame to a remote inference server given as a URL. ultralytics itself downloads the weights on first run and, by default, sends anonymous usage statistics, never images; run `yolo settings sync=False` once on the demo laptop to turn them off.
- The debug window is drawn with OpenCV on the local screen only, private by default.

## What a masjid needs to do before going live

The masjid is the organisation responsible for the system (the controller). Before installing it:

1. **Put up a sign** before the entrance, where people see it before they reach the camera. The ICO asks for the organisation running the system, the purpose, and who to contact, for example a website, phone number or email address. A suggested wording is below.
2. **Write a short data protection impact assessment (DPIA).** The ICO says a DPIA "applies in most cases relating to video surveillance". This page can serve as its starting point.
3. **Choose its lawful basis.** For a masjid this is most likely legitimate interests (helping worshippers know whether there is space, and planning for busy prayers). Because being seen entering a masjid can reveal religious belief, which is special category data under UK GDPR, the masjid also needs an Article 9 condition; condition (d), processing by a not-for-profit body with a religious aim, is the one to check first. The safest position remains the design above: no identity, no images kept, nothing that singles anyone out.
4. **Keep only what it needs.** UK GDPR sets no fixed retention period; the ICO asks for "the shortest period" needed. Frames are never kept. Crossing events and counts can be kept for as long as the masjid finds them useful for planning, and deleted after that.
5. **Name a contact** who can answer questions from worshippers about the system.

### Suggested sign

> **People counting at this entrance**
> [Masjid name] counts how many people enter and leave, so worshippers can see online whether there is space for Jumu'ah, Eid and Taraweeh. The camera does not record, does not recognise faces and stores no images: only the number of people.
> Questions: [email or phone number]

## Checklist for code review

A pull request that touches the engine or the API should confirm:

- [ ] No frame, crop or thumbnail is written to disk, a database or a log outside debug mode.
- [ ] No frame, crop or thumbnail is sent over the network, in any mode.
- [ ] Debug mode is off by default and cannot be enabled from the API.
- [ ] Events sent to the API contain only time, direction, masjid, camera and an event id made of a session id and a running number.
- [ ] Track numbers are not stored, logged or sent.

## Sources

- ICO, what the video surveillance guidance covers: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/cctv-and-video-surveillance/guidance-on-video-surveillance-including-cctv/what-does-this-guidance-address/
- ICO, complying with the data protection principles (signage, lawful basis, minimisation, retention): https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/cctv-and-video-surveillance/guidance-on-video-surveillance-including-cctv/how-can-we-comply-with-the-data-protection-principles-when-using-surveillance-systems/
- ICO, accountability and DPIAs: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/cctv-and-video-surveillance/guidance-on-video-surveillance-including-cctv/what-are-our-responsibilities-in-terms-of-accountability/
- ICO, checklist for limited CCTV systems: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/cctv-and-video-surveillance/guidance-on-video-surveillance-including-cctv/checklist-for-limited-cctv-systems/
- ICO, facial recognition technology: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/cctv-and-video-surveillance/guidance-on-video-surveillance-including-cctv/additional-considerations-for-technologies-other-than-cctv/facial-recognition-technology-frt-and-surveillance/
- ICO, special category data: https://ico.org.uk/for-organisations/uk-gdpr-guidance-and-resources/lawful-basis/a-guide-to-lawful-basis/special-category-data/
