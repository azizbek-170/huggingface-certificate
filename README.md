# Zukkobek: a personal AI agent

A small personal assistant that answers in Uzbek, Russian or English, in a browser window or in the terminal. It keeps tasks, notes and reminders, counts the days until important dates, answers questions from your own documents, reads news headlines, opens YouTube videos, does arithmetic and helps with studying. After asking for permission it can also open an app, look at the screen once or write to a Telegram contact.

The agent loop is written by hand, without an agent framework, to show how agents work.

## How it works

1. **Thought:** the LLM reads the conversation and the list of tools, then decides what to do.
2. **Action:** the LLM asks for a tool and stops. Our code runs the tool, not the LLM.
3. **Result:** the result is added to the conversation, and the loop starts again.

The loop ends when the LLM answers without asking for a tool. It also stops after 10 steps, or when the LLM stops for an unexpected reason. A failing tool does not crash the program: the error text goes back to the LLM.

| File | Purpose |
|---|---|
| `agent.py` | The agent loop |
| `llm.py` | One interface for Hugging Face, Claude, OpenRouter and Gemini |
| `webpages.py`, `alarm.py` | Wikipedia search and reading links; the reminder sound |
| `tools.py` | Tools; schemas are generated from the Python functions |
| `storage.py` | Tasks and notes in SQLite |
| `documents.py` | Reading and searching PDF, DOCX, TXT, MD, HTML and CSV files |
| `chunking.py` | Splitting documents into parts that keep their heading, table title and column names |
| `news.py` | Headlines from public RSS feeds |
| `youtube.py` | Finds a YouTube video and opens it in the browser |
| `voice/gemini.py` | Reads answers aloud with Gemini Live, one voice for every language |
| `voice/local.py` | Spare voices that run on your computer |
| `voice/my_voice.py` | Turns finished speech into your own voice |
| `voice/pronounce.py` | Splits an answer by language, so each part gets the right voice |
| `computer.py` | A short list of allowed computer actions, no shell commands |
| `telegram_bot.py` | Telegram bot that answers only its owner |
| `telegram_account.py` | Writes to contacts from your own Telegram account |
| `history.py` | Saves the conversation and shortens it for the LLM |
| `backup.py` | Daily backup and restore |
| `system.py`, `desktop.py` | What differs between Windows, macOS and Linux |
| `settings.py`, `autostart.py` | Voice and style settings; start when the computer starts |
| `web.py`, `web/` | Browser window, only on this computer |
| `main.py` | Chat in the terminal |
| `prompts/system.md` | The agent's behaviour |
| `tests/` | Tests with a fake LLM, no internet or key needed |
| `evals/` | 16 questions for a real LLM |

## Tools

- **Tasks and time:** `get_current_time`, `days_until`, `time_until`, `add_task`, `update_task`, `list_tasks`, `complete_task`, `delete_task`, `daily_summary`, `add_reminder` (once, daily, on weekdays or weekly), `list_reminders`, `cancel_reminders`
- **Memory:** `save_note`, `search_notes`, `delete_notes`, `learn_correction`, `search_documents`
- **Information:** `search_wikipedia`, `read_page`, `get_news`, `open_video`, `calculate`
- **Computer:** `open_app`, `open_site`, `change_volume`, `toggle_media`, `take_screenshot`, `look_at_screen`
- **Telegram:** `send_telegram`

Safety:

- Deleting, opening an app or site, screenshots, looking at the screen, sending a Telegram message and saving a permanent rule run only after the user confirms. The program asks, not the LLM. The Telegram bot cannot run them at all.
- `open_app` and `open_site` accept only the apps listed in `system.py` and the sites listed in `computer.py`.
- `read_page` opens only public http(s) addresses, never the local network. A link that the user did not type, or that did not come from a Wikipedia search, opens only after the user confirms.
- `calculate` does not use `eval` or `exec`. It accepts only numbers and arithmetic operators.

## Social accounts

Connect them in Settings, under "Ijtimoiy tarmoqlar". The tools of a service appear only after it is connected, and every reply or post asks first. Tokens are stored in `.env` on your computer; the YouTube permission is kept in memory for about an hour.

| Service | What it does | What you need |
|---|---|---|
| YouTube | channel statistics, comments, replies, playlists | Google's permission window. The OAuth client must list `http://127.0.0.1:8040` under "Authorized JavaScript origins". |
| Instagram | statistics, comments, replies | Business or Creator account, Meta access token |
| Facebook | Page statistics, replies, posts | a Page and a Meta access token |
| LinkedIn | public posts | access token from the LinkedIn developer page |
| Telegram bot | messages sent to the bot, sending as the bot | BotFather token and your Telegram ID |

## Chat window

- Attach a picture or a document with the button, by pasting or by dropping it. Pictures need your own key: they are never sent through the shared server, and they are not saved to disk.
- The model button opens a menu: model, thinking level and how many requests were used today (`MODELS` in `llm.py`). Zukkobek counts them itself. Google tells the daily limit only when it runs out, so the number appears after that. If the chosen Gemini model is busy, the fast one answers and the window says so.
- Past chats can be reopened or deleted. An answer can be stopped, copied or asked again.
- Reminders ring from the program itself (`alarm.py`), so the computer must be on and Zukkobek running.

## Setup

Windows PowerShell, tested with Python 3.14:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

It works as it is: with no model and no key in `.env`, questions go through the shared server (`docs/api/chat.mjs`), whose free daily limit is common to everyone. To use your own key, fill in `.env`:

| Name | Value |
|---|---|
| `LLM_PROVIDER` | `huggingface`, `claude`, `openrouter`, `gemini` or `zukkobek` (no key, shared free limit) |
| `LLM_MODEL` | for example `deepseek-ai/DeepSeek-V4.1-Flash` (Hugging Face), `claude-opus-5-6` (Claude) or `google/gemma-4-31b-it:free, nvidia/nemotron-3.5-super-vl:free` (OpenRouter; the models after the first comma are used when the first one is busy) |
| `LLM_EFFORT` | optional thinking level for Gemini and Claude: `low`, `medium` or `high` |
| `HF_TOKEN` | needed for Hugging Face |
| `ANTHROPIC_API_KEY` | needed for Claude |
| `OPENROUTER_API_KEY` | needed for OpenRouter |
| `GEMINI_API_KEY` | needed for Gemini (for example model `gemini-3.5-flash-lite`) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_ID` | optional: a bot token from BotFather and your own numeric Telegram ID. The bot answers only this ID |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | optional, see the Telegram section below |
| `IMPORTANT_DATES` | optional, copied into the database once; later add and remove dates on the Settings page. For example `2030-05-20 First event; 2030-06-15 Second event` |

Hugging Face and Claude are paid. OpenRouter has paid models and free ones with a daily request limit. Gemini has a free tier too; Google may use free-tier conversations to improve its products. The model must support tool calling.

Set your name on the Settings page. You can also enter an AI key there: it is tested with one request and then written to `.env`.

To save requests, the current time and open tasks are sent with every question, and a short, single-purpose question ends right after its tool if the result is already a complete answer (`ready=True` in `tools.py`). Everything else goes through the full loop.

## Run

Browser window:

```powershell
.venv\Scripts\python web.py
```

Terminal:

```powershell
.venv\Scripts\python main.py
```

In the terminal, add `--debug` to see every action (`Amal`) and its result (`Natija`).

```powershell
.venv\Scripts\python -m pytest
```

```powershell
.venv\Scripts\python evals\run_evals.py
```

### Languages

Choose UZ, RU or EN at the top of the window. The window, the answers, speech recognition, the reading voice, the news sources and the Telegram bot all switch to that language, and the chat is kept. The terminal version stays in Uzbek.

Texts are written in Uzbek in the code and translated in `web/tarjima.json` (`"Uzbek": ["Russian", "English"]`). `tests/test_i18n.py` fails if a text has no translation.

In Uzbek, some tool results are shown directly without asking the model again. In Russian and English the model always writes the answer, so such questions use one more request.

## Limits

- Reminders appear only while the program is open.
- Looking at the screen works with Hugging Face, OpenRouter and Gemini models that understand images, not with `LLM_PROVIDER=claude` yet.
- Two interface tests need Node.js and are skipped without it.
- The avatar photo is stored in `data/`, so it never reaches the repository. Change it on the Settings page. Without a photo, a robot face is shown.
- Live voice chat sends what it hears without a check, so say it again if a word was misheard.
- Voice input uses the browser's own speech recognition. It depends on the browser, and the recording may be sent to the browser maker's servers.
- With `GEMINI_API_KEY` in `.env`, answers are read aloud by Gemini Live in one voice for every language, so their text goes to Google. This model is a preview and may change.
- Without that key, or if Gemini does not respond, two models on your computer read the answers and the text is not sent anywhere: [Gapiring v2](https://huggingface.co/islomov/gapi-uz-gapiring-v2) for Uzbek and [Supertonic 3](https://huggingface.co/Supertone/supertonic-3) for English, Russian, German and other languages. They are downloaded once, about 500 MB in total, and use up to about 700 MB of memory. Clear the checkbox under the avatar to turn speech off.
- On the Sozlamalar page you can read a short text aloud, and the agent then speaks every language in a voice close to yours. It uses [kNN-VC](https://github.com/bshall/knn-vc) (MIT) in an [ONNX copy](https://huggingface.co/OpenVoiceOS-Model-Exports/knn-vc) of about 470 MB: finished speech is rebuilt from pieces of your recording. Those pieces are stored in `data/voice.npz`, which git ignores. Your voice can be rebuilt from that file, so do not share it. Record only your own voice.
- If a word sounds wrong, tell the agent how it is read, or add it to `prompts/talaffuz.txt`.
- When you correct the agent's wording or pronunciation in chat, it saves the correction in `data/` and sees it with every later question. The Xotira page lists corrections and lets you remove them.
- Scanned PDFs without text cannot be searched.

## Privacy

Tasks, notes, reminders, documents and the profile are stored only in `data/` on your computer, and keys only in `.env`. Git ignores both. The conversation and tool results, including tasks, notes and matching parts of documents, are sent to the LLM service you choose. Without a key they go to Google through the server on zukkobek-agent.vercel.app, which stores nothing. Screenshots are never sent through that server: looking at the screen needs your own key.

## Credits

The idea of combining chat, calendar, documents and news in one window comes from [A01](https://github.com/xamidjonovk/A01) by Komiljon Xamidjonov. No A01 code or artwork is used here.

Uzbek voice: Gapiring by [Gapi](https://gapi.uz), an adaptation of [Kyutai Pocket TTS](https://huggingface.co/kyutai/pocket-tts), CC BY 4.0. Other languages: Supertonic 3 by Supertone, OpenRAIL-M licence.

The list of English words in `prompts/inglizcha.txt` comes from the [CMU Pronouncing Dictionary](https://github.com/cmusphinx/cmudict) (license text in the file). The words were selected with [wordfreq](https://github.com/rspeer/wordfreq) data (CC BY-SA 4.0).

## 🎓 Fundamentals of Agents – Hugging Face

I completed Unit 1 of the [Hugging Face Agents Course](https://huggingface.co/learn/agents-course) and passed the final quiz with 90%.

![Certificate](https://huggingface.co/datasets/agents-course/certificates/resolve/main/certificates/azizbek-170/2026-12-24.png)

### What the unit covers
- How an agent works: Thought → Action → Observation
- How an LLM decides which tool to use
- How tools let an agent act, not just write text

## License

The code is under the [MIT License](LICENSE). The voice models and the word list in `prompts/inglizcha.txt` keep their own licenses, listed under Credits.

---

## O'zbekcha

Oynaning tepasida UZ, RU va EN tugmalari bor: yozuvlar, javoblar va ovoz tanlangan tilga o'tadi.

Zukkobek shaxsiy AI agent, brauzer oynasida yoki terminalda ishlaydi. U vazifa va eslatmalarni yuritadi, muhim sanagacha necha kun qolganini aytadi, konspektingizdan javob topadi, yangiliklarni ko'rsatadi, hisoblaydi va o'qishga yordam beradi.

1. Yuqoridagi **Setup** buyruqlarini bajaring.
2. `.env` faylini to'ldiring.
3. Brauzer oynasi uchun `.venv\Scripts\python web.py`, terminal uchun `.venv\Scripts\python main.py` ni ishga tushiring.

Vazifa, eslatma, hujjat va profil kompyuteringizdagi `data/` papkasida turadi va GitHub'ga yuklanmaydi. Lekin suhbat va tool natijalari siz tanlagan LLM xizmatiga yuboriladi.

## Telegram akkauntdan xabar yozish (ixtiyoriy)

Zukkobek kontaktlaringizga o'z akkauntingizdan yozadi. Har safar kimga va qanday matn ketishini ko'rsatib, ruxsat so'raydi.

1. https://my.telegram.org saytida **API development tools** bo'limidan `api_id` va `api_hash` oling.
2. Ularni `.env` ga yozing: `TELEGRAM_API_ID` va `TELEGRAM_API_HASH`.
3. Terminalda bir marta `python telegram_account.py` ni ishga tushirib, akkauntingizga kiring.

Kirish belgisi `data/telegram_session.txt` da turadi. U akkauntingizga to'liq yo'l ochadi, hech kimga bermang. Chiqish: `python telegram_account.py --chiqish`.

## Ekranga qarash

"Ekranimga qara" desangiz, ruxsatdan keyin bitta surat olinib, AI xizmatiga (masalan, Gemini) yuboriladi. Surat kompyuterda saqlanmaydi. Model rasmni tushunadigan bo'lishi kerak.

## Suhbat, zaxira nusxa va avtomatik ishga tushish

- **Suhbat** `data/agent.db` da saqlanadi va agent qayta ochilganda davom etadi. LLM'ga faqat oxirgi 10 ta savol-javob yuboriladi. "Yangi suhbat" tugmasi (Telegram'da `/yangi`) uni o'chiradi.
- **Zaxira nusxa** har kuni `data/zaxira/` ga olinadi, oxirgi 7 tasi saqlanadi. Ro'yxat: `python backup.py`. Tiklash (avval agentni yoping): `python backup.py 2030-01-31`.
- **Avtomatik ishga tushish** Sozlamalar sahifasida yoqiladi (Windows, Mac va Linux).

## Building the installers

The installed program needs no Python. Its data and keys are kept outside the program folder: `%LOCALAPPDATA%\Zukkobek` on Windows, `~/Library/Application Support/Zukkobek` on macOS, `~/.local/share/zukkobek` on Linux. `.env` and `data/` of this project are never packed.

### Windows

```powershell
.venv\Scripts\python -m pip install -r installer\requirements.txt
.venv\Scripts\python -m PyInstaller installer\zukkobek.spec --noconfirm
```

Then compile `installer\zukkobek.iss` with [Inno Setup 7](https://jrsoftware.org/isinfo.php). The result is `installer\Output\Zukkobek-Setup.exe`. Sending messages from your own Telegram account is not available in the installed program yet.

### Phone

`docs/app/` is a small version for Android and iPhone that installs from the browser: open <https://zukkobek-agent.vercel.app/app/> and add it to the home screen. It has the same agent loop, written in JavaScript (`core.js`), with tasks, notes, day counting and a calculator. Tasks and notes stay on the phone. No key is needed: questions go through `docs/api/chat.mjs`, a Vercel function that adds the shared key from the `GEMINI_API_KEY` environment variable of the Vercel project and stores nothing. Everyone shares that key's free daily limit, so a user can add their own key, and then the phone talks to Gemini directly. Use a key from a separate Google project without billing, so that visitors cannot spend money or your own limit. GitHub Pages has no server, so there only an own key works. It has no voice, documents, news or timed reminders, and it does not sync with the computer.

Tests: `node --test tests/phone.test.mjs` (also run by `pytest` when Node.js is installed).

### macOS and Linux

Run the **Dasturlarni yig'ish** workflow on the repository's Actions page. It runs the tests, builds the program for all three systems, opens it once and keeps the results under Artifacts. Enter a release name such as `v1.3.0` to attach the files to that release as well; if there is no such release yet, the workflow opens it:

- `Zukkobek-Mac.dmg` for Macs with Apple silicon. It is not signed, so macOS asks for permission in System Settings, Privacy & Security.
- `Zukkobek-Linux.deb` and `Zukkobek-Linux.tar.gz` for Ubuntu 24.04 or newer and similar systems.

Differences: on a Mac, pause works only for Spotify and Music, and screenshots need the Screen Recording permission. On Linux, volume needs `wpctl` or `pactl`, pause needs `playerctl`, and screenshots need `gnome-screenshot`, `spectacle`, `grim` or `scrot`.
