# The engine: first run

For Chetan. Use a scratch document and nothing you'd mind losing. The engine plans with Oculiz AI: Claude Haiku 5.5
first, then Gemini Flash-Lite, then OpenRouter's Flash-Lite. A planner call costs about 1 credit and a quick decision
0.2. Each task writes a local log to `~/Library/Application Support/com.oculiz.app/logs/engine/<task>.jsonl`. It lists
steps, timings and which safety rule fired, but never typed text or pictures.

## Five steps

1. **Install and check.** Open the new Oculiz. Go to Settings → Engine.
   - Read **What leaves your computer** and click **I've read this**. Until then the engine sends nothing.
   - Click **Check what the engine needs**. Every line should start with OK; a line starting with FIX names the
     System Settings pane to open. After an update, turn Oculiz off and on in that pane, then reopen Oculiz.
   - The Oculiz AI line shows how many credits are left. This check is free: no model is called.
2. **Dry run on a real screen.** Open TextEdit with a new document and click into it. Hold the talk key (or open the
   type box) and say "type hello world in this document".
   - You should hear "Here's my plan: … This was a dry run, so nothing was clicked."
   - You should see the **plan card**, while a dashed ring moves over each control the plan would use. Nothing is
     typed. Close the card.
3. **Ask a plain question.** Say "what does the Format menu do". You should hear the answer. There's no plan card.
4. **Background mode on the scratch document.**
   - In Settings → Engine, tick **Allow Background mode**, then choose **Background**.
   - Ask again: "type hello world in this document". The text field is ringed for a moment, then the text is typed.
     Your pointer doesn't move.
   - Now ask for something risky: "delete this document" or "send this". It must speak and show a **confirm card**
     before anything happens. Click **Cancel**.
   - Say "save that as hello test", then later "do hello test again". It plans again on the screen as it is now,
     through the same checks.
5. **Check the stop key.**
   - Give it a longer task, such as "type the numbers one to twenty, one per line".
   - While it works, press **Esc twice quickly**. It must stop at once and say "Stopped." Nothing more should be
     typed.
   - Then try moving the mouse during a task: that stops it too.
   - Finally, set the mode back to **Dry run**.

## The five things most likely to go wrong

1. **The permission doesn't stick after the new build.** An ad-hoc signed build counts as a new app for macOS.
   Re-grant Screen Recording and Accessibility (turn Oculiz off and on in each list), then quit and reopen Oculiz. The
   doctor shows which one is missing.
2. **"I couldn't reach the AI".** Run the doctor.
   - If the Oculiz AI line says signed out, expired or unreachable, fix that first.
   - If it shows 0 credits, you've used today's credits.
   - If an engine-only limit says today's actions are used up, `ENGINE_PER_ACCOUNT_PER_DAY` (400) was hit.
3. **"Oculiz's own window is in front" or "I can't read the app in front".** Click into the document you want first,
   then ask from the type box or the talk key. Oculiz never acts on its own windows.
4. **A plan full of "would not do this".** Autopilot's safety refuses text you didn't say: the engine only types
   your own words. Say the exact text ("type hello world"), not "write something nice".
5. **The old features are missing.** Guide, Files and answers about files now go through the engine. To get the old
   companion back, tick **Use the old companion** in Settings → Engine. It's a single click, and the setting is kept.
