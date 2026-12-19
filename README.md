# Court board trackers

Latest scripts for the BHC Board Tracker and DHC Board Tracker bookmarks. The bookmarks load these files each time they are clicked, so colleagues get updates without re-installing.

The public install pages and guides moved to BoardWatch: https://board-watch.github.io/ (the old pages under `docs/` now redirect there).

- `bhc-tracker.js`: Bombay High Court display boards (principal seat and benches)
- `dhc-tracker.js`: Delhi High Court display board
- `sc-tracker.js`: Supreme Court of India display board (cdb.sci.gov.in) and full lists (wdb.sci.gov.in). Ends with a signature line (`//#bwsig=`) that the BoardWatch bookmark checks when the tracker is carried across to wdb.sci.gov.in, which blocks downloads.
- `khc-tracker.js`: High Court of Karnataka display board (judiciary.karnataka.gov.in): Principal Bench at Bengaluru, Dharwad and Kalaburagi Benches, with the day's cause lists read from the same site.

© 2026 Adv. Virendrasinh V. Tapkir. All rights reserved. Shared with colleagues for testing only and licensed solely for tracking your own matters. Not to be copied, modified, reverse-engineered, de-obfuscated, sold or passed on without the author's prior written permission. Not an official court tool.

## Court sitting days (`sitting.json` on the `live` branch)

`collector/sitting.py` runs in the live workflow and writes `sitting.json`: for each court (`bhc-B`, `bhc-N`, `bhc-A`, `bhc-K`, `bhc-G`, `dhc`, `sc`, `khc-B` Bengaluru, `khc-D` Dharwad, `khc-K` Kalaburagi) and each of the next 30 days, `[status, why, source]`.

- status: `open` (regular sitting), `vacation` (only vacation benches sit), `special` (calendar says closed but judges' cause lists are out), `closed`
- source: `calendar` (collector/calendar.json plus the BHC calendar PDF and SC Calendar page read live), `notice` (a court notice declaring a holiday or working day), `causelist`, `board`
- `hours` (usual sitting hours: start, lunch, end; from `calendar.json` "hours") and, for Bombay HC benches, `rooms`: {date: {court room: {coram, lists: {"Daily Main": "11:00", ...}}}} read from page 1 of each judges' cause list for today and the next sitting day
- Karnataka HC: calendar only (no notices read yet); cause lists are searched for a few court halls on days the calendar says are not sitting days, so a declared sitting Saturday shows as `special`
- `today`, `next` (next regular sitting day) and `notices` (every holiday or working-day notice read, with the dates found, so they can be checked)

Each year, add the new calendar to `collector/calendar.json` (BHC publishes in December, DHC in October, SC in September).
