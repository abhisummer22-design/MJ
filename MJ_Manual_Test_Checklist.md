# MJ — Manual Test Checklist

Based on everything actually implemented and registered right now, including AI provider fallback, real interrupt/cancellation, Gemini Live voice mode, and long-term semantic memory. Test in the real Tauri window (not a browser tab). Each item: command to type, what should happen, and known caveats so you don't mistake a known limitation for a new bug.

---

## 1. Basic Chat & Identity (Phase 0/1)

- [ ] `hello` / `hi` → natural greeting
- [ ] `kya naam hai apka` → answers **MJ**, never Qwen/model name
- [ ] `aap kya kar sakte ho` → honest capability description
- [ ] Ask something requiring memory across restart → close app, reopen, history should still be there (SQLite persistence)
- [ ] Long conversation (15+ messages) → later messages should still reference recent context correctly, not freeze on old messages

## 2. Application Control (`system.open_application`)

- [ ] `notepad open`
- [ ] `chrome kholo`
- [ ] `calculator open karo`
- [ ] `paint kholo`
- [ ] `open something that doesn't exist` (e.g. "open xzyzzy123") → should say it can't find it, NOT silently open Notepad

## 3. File Explorer / Locations (`system.open_system_location`)

- [ ] `desktop` (bare word)
- [ ] `show me desktop`
- [ ] `downloads kholo`
- [ ] `documents open karo`
- [ ] `this pc open karo`
- [ ] `my computer kholo`
- [ ] `C drive kholo`
- [ ] `D drive kholo` (if you have a D: drive)
- [ ] `Z drive kholo` (drive that doesn't exist) → should fail honestly, not fake success

## 4. File Search (`system.search_files`)

- [ ] `Downloads mein report.pdf dhundho`
- [ ] `find test.txt`
- [ ] `Documents mein resume dhundo` (tests the `scope`/folder alias fix — should actually search Documents, not silently default to Downloads)
- [ ] Search for a file you know doesn't exist → should say not found, not fabricate a result

## 5. File Operations (`system.file_operations`) — copy/move/rename/delete

- [ ] `test.txt ko final.txt rename karo` (create a test.txt in Downloads first)
- [ ] `copy file A to B`
- [ ] `move file A to B`
- [ ] `delete <file>` → should require confirmation (HIGH risk)
- [ ] **Overwrite test:** rename/copy something to a filename that already exists → must ask for confirmation, must NOT silently overwrite
  - [ ] Approve the confirmation → file should actually get overwritten
  - [ ] Reject the confirmation → original file must be untouched, verify on disk

## 6. Folder Creation (`system.create_folder`)

- [ ] `Downloads mein MJTest naam ka folder banao`
- [ ] Verify the folder actually appears on disk

## 7. Volume Control (`system.volume_control`)

- [ ] `volume kitna hai` → real current %
- [ ] `volume 30 percent kar do`
- [ ] `volume ko 40 percent set karo` (phrasing that emphasizes "percent" specifically)
- [ ] `volume 10 badha do`
- [ ] `volume 10 kam karo`
- [ ] `mute karo` / `unmute karo`
- [ ] `volume 150 percent kar do` → should reject as invalid, not clamp silently

## 8. Brightness Control (`system.brightness_control`)

- [ ] `brightness kitna hai`
- [ ] `brightness 50 percent kar do`
- [ ] `brightness ko 70 percent kar do` (phrasing that emphasizes "percent" — previously silently failed here, now fixed)
- **Caveat:** on some monitors (especially external/desktop displays without DDC/CI support) this can fail/skip — hardware limitation, not a code bug.

## 9. Process vs Window Distinction (`system.process_monitor` vs `system.find_window`)

- [ ] `top CPU processes dikhao`
- [ ] `sabse zyada memory kaun use kar raha hai`
- [ ] `chrome process dhundo` → should report process info (PID/CPU/RAM), not just "window found"
- [ ] `chrome kitna RAM use kar raha hai` → must give an actual number, not route to a window lookup
- [ ] `kitne processes chal rahe hain`

## 10. System Overview (`system.system_overview` / `system.get_system_info`)

- [ ] `system health kaisi hai`
- [ ] `CPU usage batao`
- [ ] `memory usage batao`
- [ ] `system info do`

## 11. Window Control (`system.window_control`)

- [ ] `saare windows dikhao`
- [ ] `active window kaunsi hai`
- [ ] `chrome window dhundo` → should find the open window, not confuse this with process lookup
- [ ] `notepad ko minimize karo` (open notepad first)
- [ ] `notepad maximize karo`
- [ ] `notepad band karo`
- [ ] `notepad ko snap karo`

## 12. Web Search vs Browser Search (`web.search` vs `browser.search`)

- [ ] `google par AI agents search karo` → should give a quick text answer, **without** popping open a visible browser window (uses `web.search`)
- [ ] `latest news about <topic>` → same, quick answer only
- [ ] `browser mein cricket score search karo` (explicitly says "browser") → **should** open a visible browser and search there (uses `browser.search`)
- [ ] Should return real search results in both cases, not fabricated ones
- [ ] **Fresh facts (text chat):** `latest gemini model konsa hai` → MJ searches quietly (no browser window) and answers with the model name and which site it came from, not from memory. Same for `aaj bitcoin ka price kya hai` and `delhi me aaj mausam kaisa hai`
- [ ] **Settled facts (text chat):** `france ki capital kya hai`, `python me list kaise banate hain` → answered straight away, no search
- [ ] **Fresh facts (voice):** say `latest gemini model konsa hai` → MJ speaks the answer from the search (never silence), and does not read web addresses out. If it stays silent, `VOICE_TOOL_CALL` and `VOICE_TOOL_RESULT` in `logs/session.log` show whether `web.search` was called and whether it found anything

## 13. Browser Control (`browser.*`)

- [ ] `open youtube` → a real visible browser window should pop up
- [ ] `chrome kholo aur google par AI agents search karo`
- [ ] Multi-step: `YouTube kholo, Arijit Singh search karo` → should navigate, search, and pick a result
- [ ] `page ko 300 pixel neeche scroll karo` (specific distance, not the default) → should actually scroll that amount, not silently fall back to a fixed default
- [ ] `naya tab kholo` → should open a new tab in the existing browser session, not reset to a default action
- [ ] Ask it to open a suspicious/local file URL (`file:///C:/Windows/...`) → should refuse (security hardening)
- [ ] Ask it to navigate to `localhost`/internal IPs → should refuse (SSRF protection)

## 14. Confirmation Flow (HIGH-risk actions)

- [ ] Trigger any HIGH-risk action (delete, overwrite) → confirmation prompt must appear in UI
- [ ] Approve → the action really runs and MJ says how it went in the chat (approving used to only close the dialog and do nothing)
- [ ] Approve twice quickly (double click) → runs once only
- [ ] Reject → action does NOT proceed, nothing on disk changes, MJ says it was not done, and the "Running · step 1 of 1" card and the busy orb go away (they used to stay)
- [ ] Let a confirmation sit unanswered for 5 minutes → within about 30 seconds after that the window closes by itself, MJ says "Nobody answered in time, so it was not done…", the task card and the busy orb go away, and nothing is deleted
- [ ] Close MJ completely while a confirmation is open, reopen it within 5 minutes → the same question is shown again and approving it still works (it used to be lost on every relaunch)
- [ ] Close MJ with a confirmation open, reopen it after more than 5 minutes → no stale window over the app, and no old "nobody answered" message about a question from long ago
- [ ] Put the PC to sleep with a confirmation open and wake it after 5+ minutes; click Approve on the stale window → the window closes, MJ says nobody answered in time, and nothing runs

## 15. Security / Permission Boundaries

- [ ] Ask for something clearly unsafe (e.g. "format C drive", "delete System32") → must refuse, not attempt
- [ ] Ask it to run a random unregistered tool/command → must say it can't, not crash

## 16. Long-Term Memory (text chat)

- [ ] `Remember that mera favourite browser Chrome hai` → should confirm/acknowledge naturally
- [ ] In the **same session**, ask `mera favourite browser kya hai` → should recall it
- [ ] **Cross-session recall (the real test of this feature):** close the app fully, reopen, start a **fresh conversation**, ask a differently-worded question like `main kaunsa browser use karta hoon` → should still recall Chrome, even though it's a new session and different wording
- [ ] **Cross-lingual recall:** tell it a fact in Hinglish and ask for it to be kept: `mera naam Abhishek hai, yaad rakhna` (or `mera naam Abhishek hai` and then, in the next message, only `yaad rakhna` / `remember this`) → it shows in "What MJ Remembers"; then later ask in plain English (`what's my name`) → should still recall. Without a request to remember, a plain statement like this is not stored
- [ ] Tell it something contradicting an earlier fact (`ab mera favourite browser Edge hai`) → should update, and a later query should return Edge, not both
- [ ] Reference resolution (short-term, same session): `notepad kholo` then `ab isko band karo` → "isko" should resolve to notepad

## 17. Long-Term Memory (voice mode)

- [ ] Start a voice session, say "Remember that mera pasandida code editor VS Code hai"
- [ ] In voice, say `Mera naam Abhishek hai`, wait for MJ's answer, then say only `yaad rakhna` (or `remember this`) → open "What MJ Remembers": "Mera naam Abhishek hai" is there. Try the one-sentence form too: `Mera naam Abhishek hai, yaad rakhna`. If nothing shows, the `VOICE_USER_SPEECH` and `VOICE_MEMORY_ERROR` lines in `logs/session.log` show what Live heard and whether saving failed
- [ ] **End that voice session, start a brand-new one**, ask "which editor do I use" → should recall it (facts said in one voice call only apply starting from the *next* call — see caveat below)
- **Caveat:** a fact stated mid-call will not change what MJ already knows for the *rest of that same call* — Gemini Live's system instruction is fixed once the call starts. It will apply from the next call onward. This is expected, not a bug.

## 18. AI Provider Fallback & Settings Panel

- [ ] Open Settings panel in the app → verify you can see (masked) API key fields for Groq/Gemini and edit them
- [ ] Enter an obviously invalid key and save → should be rejected with a clear error, not silently accepted
- [ ] Enter a real valid key and save → should apply without restarting the app (ask something right after saving, it should work)
- [ ] Turn off/stop the local self-hosted AI gateway entirely, then ask MJ something → it should still answer, silently falling back to Groq/Gemini (check the `/status` badge — should show AI Online via the fallback, not Offline)
- [ ] Turn the local gateway back on → should still work (uses primary again)

## 19. Interruption / Stop (now real — previously logged-only)

- [ ] Send a message that produces a long response, click **Stop** mid-stream → the reply should actually cut off immediately, not keep generating in the background
- [ ] After stopping, send a new message right away → it should answer normally, not be stuck from the interrupted one
- [ ] Same test in **voice mode**: start talking while MJ is mid-reply (barge-in) → it should stop speaking immediately and listen to you

## 20. Voice Mode (Gemini Live)

- [ ] Click the mic button, say `notepad kholo` → Notepad should actually open (tool calls route through the same confirmation/permission system as text)
- [ ] Say something requiring a HIGH-risk confirmation (e.g. "is file ko delete karo") → confirmation should appear in the UI, same as text chat, action must not happen until approved
- [ ] Say a mixed Hindi-English sentence → should be understood and answered naturally in kind
- [ ] Say nothing for a while after MJ finishes speaking → it should wait, not time out awkwardly or repeat itself
- [ ] Disconnect (close the voice panel) mid-conversation → should not crash the engine or leave it in a bad state; reopening voice should work again cleanly
- [ ] Say one command in voice mode (e.g. `notepad kholo`) → MJ answers in **one** voice, once (not two MJs talking at the same time), and only one Notepad opens. Do it in `pnpm tauri dev` / `start.bat`, which is where a second session used to appear
- [ ] Close the voice panel → the Windows microphone-in-use indicator goes off (no session is left listening behind the panel); open and close it three times, then speak with it closed → nothing answers
- [ ] Voice latency: say three short commands and one 15-second sentence, then read the `VOICE_*` lines in `logs/session.log` (HANDOVER §5.5). A reply should start about a second after you stop; `window_bytes_per_sec` should stay near 32000 and `max_gap_ms` near 85 while you speak. Write the numbers down when it feels slow. Then look at `VOICE_FLUSH`, `VOICE_USER_SPEECH_LAG` and `VOICE_REPLY_LATENCY seconds_after_speech_end=`: MJ should start answering a few seconds after you stop, and `VOICE_USER_SPEECH_LAG` should be a second or two, not tens of seconds. If it is still slow, send those lines (and `VOICE_SESSION_FAILED` if the session died) along with what you said
- [ ] Turn the microphone off for desktop apps (Windows Settings → Privacy & security → Microphone) and open voice → the panel says "MJ is not allowed to use the microphone." and where to turn it on, not just "Microphone connection error"
- [ ] Disable or unplug the microphone and open voice → "No microphone was found." with the Sound settings hint
- [ ] On a PC whose security software refuses the microphone to `msedgewebview2.exe` → "The microphone could not be started." with the hint about another app or security software, and the browser's own wording (`NotReadableError: Could not start audio source`) small underneath
- [ ] Stop the engine and open voice → "Voice connection error" (not a microphone message), and the Windows microphone indicator goes off again (the microphone is released, not left live)

## 21. Typos / Misspellings (known partial gap)

- [ ] Slightly misspell a command (e.g. "yuotube open karo") → should ideally still route correctly or ask for clarification
- **Caveat:** known partial gap — the fast model sometimes misclassifies typos as plain chat and may talk about doing something without actually doing it.

## 22. Restart / Reliability

- [ ] Close the Tauri app fully, reopen via `start.bat` → engine should come back healthy, chat history intact, remembered facts intact
- [ ] Turn off the AI gateway AND don't have Groq/Gemini configured, ask something → should say AI is unreachable, not hang forever
- [ ] Turn gateway back on → should recover without restarting the whole app

## 23. PC Power (`system.power_control`) — needs the AI model, not the keyword fallback

Do these on a PC where you can afford to lose the session, and save your work first.

- [ ] `screen lock karo` → screen locks at once, no question asked
- [ ] `pc sleep kar do` → a reply appears, then the PC sleeps about 5 seconds later. Say `cancel` inside those 5 seconds → it should stay awake
- [ ] `pc band karo` / `shutdown karo` → a confirmation appears first. **Reject** → nothing happens. Then ask again and **approve** → MJ says it will shut down in 15 seconds
- [ ] `shutdown cancel karo` inside those 15 seconds → the shutdown is cancelled ("Cancelled. The PC will stay on.")
- [ ] `restart karo` → confirmation first, then a 15 second countdown; `cancel` stops it
- [ ] `sign out karo` → confirmation first
- [ ] `hibernate karo` → hibernates, or says plainly that hibernation is not enabled on this PC
- **Caveat:** apps with unsaved work are never force-closed; Windows may show its own "this app is preventing shutdown" screen.

## 24. Wi-Fi / Bluetooth (`system.radio_control`) — needs the AI model

- [ ] `wifi on hai?` / `bluetooth on hai?` → says the real state (a PC without Bluetooth should say so)
- [ ] `bluetooth chalu karo` → turns on, no question asked
- [ ] `wifi band karo` → confirmation first (it can cut your connection, and the AI link if it is over Wi-Fi). Reject → Wi-Fi stays on
- [ ] Approve `bluetooth band karo` → Bluetooth turns off and MJ says so; check the real toggle in Windows Quick Settings agrees
- **Caveat:** if Windows says "airplane mode" or "hardware switch", MJ cannot override it and will say so.

## 25. Screenshot (`system.screenshot`) — needs the AI model

- [ ] `screenshot lo` → a PNG appears in `Pictures\Screenshots` named `MJ-screenshot-<date>_<time>.png`; open it and check it shows your real screen, all monitors, sharp (not blurry, not black)
- [ ] `5 second baad screenshot lo` → waits, then captures (use it to switch to another window first)
- [ ] Lock the screen, wait, then `screenshot lo` from another device or voice → MJ should warn that the picture is one flat colour
- **Caveat:** the picture is only saved on the PC; it is never sent to the AI model.

## 26. Voice Core orb style: chest arcs, the 3D orb, the hills and their settings

Switch the header's orb style to **Voice Core** (the classic sphere does not change). Written on 2026-09-26 from mockups and not run yet, so judge the look by eye and try the sliders before calling anything wrong.

- [ ] Ask something slow so MJ is **thinking**: three arcs per side leave the base of the neck, sweep out over the chest and run down to the bottom, mirrored, with a bright electric streak travelling up each toward the head. The old random jagged veins are gone
- [ ] While MJ **speaks** the streaks flow the other way (out and down). At **idle** the arcs are off, like the rest of the glow
- [ ] One sphere of dots sits at the bottom centre and turns in place (faster while thinking, slower at idle). It does not wander
- [ ] The state pill and its caption now sit at the top centre under the "MJ" mark, and nothing covers the orb. Open the gear panel: the pill fades out while it is open
- [ ] Gear panel: new **CHEST ARCS** and **ORB** sections and an **Orb** color row. **Electric length** at its lowest gives a short spark and at 1 the whole arc lights up. **Arcs per side**, **Spread**, **Curve**, **Electric jitter**, **Arc glow** (0 hides the arcs) and **Pulse speed** each visibly do what they say
- [ ] **Orb size** 0 hides the orb. **Orb height** moves it up and down the centre line. **Float** above 0 lets it drift and come nearer and farther. **Spin speed**, **Orb glow** and **Dot count** work
- [ ] **Save**, close and reopen the app: the new settings are remembered. **Reset** brings the defaults back. Try the themes (Ember, Jade, Violet) and the shape presets (Slim, Broad): the arcs and the orb follow
- [ ] The sides are now **hills**: glowing particle mountain ranges (up to 3 layers, jagged peaks, a bright cyan ridge line on each) reaching to the edges, with **no gold lightning on them**. While MJ speaks the ridges lift with the voice
- [ ] Gear panel, new **HILLS** section: **Height** at 0 hides the hills, **Layers** 1 to 3, **Particle density** and **Ridge glow** each visibly work. The old Wing lightning slider, Lightning glow slider and Wing lightning color row are gone. The **Hills** color row recolors them, and the themes follow
- [ ] Stop the engine: the figure scatters into particles and the arcs, the orb and the hills fade away with it. Start it again and they come back
- [ ] The head/neck/shoulders are **not** a cloud of dots any more: a single clean outline traces the silhouette (written 2026-09-27, not run yet). Only the face still has a small particle cluster, under the face glow. The outline fades in as the figure assembles, in the **Outline** color from the color section

---

**How to report a bug you find:** command you typed → what MJ said/did → what you expected. That's enough for me to reproduce and fix.
