# The engine: first run

For Chetan. Use a scratch document and nothing you'd mind losing. Each task writes a local log to
`~/Library/Application Support/com.oculiz.app/logs/engine/<task>.jsonl`. It lists steps, timings and which safety
rule fired, but never typed text or pictures.

## Five steps

1. **Install and check.** Open the new Oculiz. Go to Settings → Engine.
   - Read **What leaves your computer** and click **I've read this**. Until then the engine sends nothing.
   - Click **Check what the engine needs**. Fix any line that starts with FIX: it names the System Settings pane.
     After an update, turn Oculiz off and on there, then reopen Oculiz.
2. **Dry run on a real screen.** Open TextEdit with a new document. Hold the talk key (or open the type box) and
   say "type hello world in this document".
   - You should get a **plan card**: the steps, each command, and "Dry run: nothing was clicked". Nothing is typed.
   - In the log, the `plan` event has `frame_px` set when a picture was sent, and the `line` events show the rule
     each command would meet.
3. **Ask a plain question.** Say "what does the Format menu do". You should hear an answer, with no plan card.
4. **Background mode on the scratch document.**
   - In Settings → Engine, tick **Allow Background mode**, then choose **Background**.
   - Ask again: "type hello world in this document". It should type into TextEdit without moving your pointer.
   - Now ask for something risky: "delete this document" or "send this". It must show a **confirm card** before
     anything happens. Click **Cancel**.
5. **Check the stop key.**
   - Give it a longer task, such as "type the numbers one to twenty, one per line".
   - While it works, press **Esc twice quickly**. It must stop at once and say "Stopped." Nothing more should be
     typed.
   - Then try moving the mouse during a task: that stops it too.
   - Finally, set the mode back to **Dry run**.

## The five things most likely to go wrong

1. **The permission doesn't stick after the new build.** This build is ad-hoc signed, so macOS treats it as a new
   app. Re-grant Screen Recording and Accessibility (turn Oculiz off and on in each list), then quit and reopen
   Oculiz. The doctor shows which one is missing.
2. **"I couldn't reach the AI".** The worker's `engine` route isn't deployed yet. Deploy the worker (it adds the
   `AI_MODELS_ENGINE_CHAIN` vars and `ENGINE_PER_ACCOUNT_PER_DAY`; Haiku first needs
   `OPENROUTER_FOR_USERS = "1"`), then try again. Until then every engine request
   fails here, because no model is called.
3. **"I can't read the app in front".** The window you want wasn't in front, or Accessibility is missing. Click
   into the document first, then ask.
4. **A plan full of "would not do this".** Autopilot's safety refuses text you didn't say: the engine only types
   your own words. Say the exact text ("type hello world"), not "write something nice".
5. **The old features are missing.** Guide, Files and answers about files now go through the engine. To get the old
   companion back, tick **Use the old companion** in Settings → Engine. It's a single click, and the setting is kept.
