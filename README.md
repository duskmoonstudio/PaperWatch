# Paper Watch

**Download:** [apps.duskmoonstudio.com/paperwatch](https://apps.duskmoonstudio.com/paperwatch/) ·
[Windows installer](https://github.com/duskmoonstudio/PaperWatch/releases/latest/download/PaperWatch-Setup.exe) ·
[ARM64 installer](https://github.com/duskmoonstudio/PaperWatch/releases/latest/download/PaperWatch-Setup-arm64.exe) ·
every installer is built from this source by GitHub Actions ([build.yml](.github/workflows/build.yml)).

*Created by **Arun V T**, Research Scholar, Department of Aerospace Engineering, IIST, Thiruvananthapuram.
Questions, suggestions and bug reports: [mail2arunvt@gmail.com](mailto:mail2arunvt@gmail.com) (attach `paperwatch.log`
from the data folder when reporting a problem). Credits are in the app under **About & credits**.*

*Free for academic use. Please don't redistribute modified versions without credit.*

A local web app that watches journals for new papers, downloads them using your
institute's subscription, and summarises each one with the details you care about.

```
Crossref (new papers per journal) → relevance screening → PDF download (campus access)
→ LLM reads the paper → your fields + summary → dashboard / CSV
```

## Where to run it

Run it on a computer **connected to the institute network** (a lab PC or your office
machine). Publishers recognise the institute by its IP address, so downloads only work
from there — not from home, unless you're on the institute VPN.

## Install as a Windows app (recommended)

1. Install **Python 3.10+** from python.org. On the first screen, tick **"Add python.exe to PATH"**.
2. Unzip Paper Watch somewhere permanent, e.g. `D:\PaperWatch`.
3. Double-click **`Install Paper Watch.bat`**. The first time it downloads its components, which
   takes a few minutes. It then creates **Paper Watch** shortcuts on the Desktop and in the Start Menu.

Paper Watch then works like any other program:

- **Window:** it opens in its own window, with an icon in the system tray near the clock.
- **Closing:** closing the window keeps it running in the tray, so scheduled journal checks still
  happen. Click the tray icon to reopen it.
- **Tray menu** (right-click the icon):
  - **Start with Windows:** checks your journals even if you never open the app
  - **Open PDF folder**
  - **Open in web browser**
  - **Quit Paper Watch**
- **PDFs:** they open in your normal PDF viewer.
- **Starting twice:** opening it again while it's running just brings the window forward.

To remove it, double-click `Uninstall Paper Watch.bat` (your `data` folder is kept), then delete
the folder. Errors are logged to `data\paperwatch.log`.

Paper Watch opens in **its own window**: a native Windows window with its own taskbar icon, drawn by
Microsoft's WebView2 component (part of Windows 10 and 11; the installer adds it if it is missing).
No browser is involved. If that window can't open (WebView2 missing, or the window component could not be
installed for your Python version), Paper Watch falls back to Microsoft Edge or Google Chrome in app mode
(a window with no tabs or address bar, using a separate profile in `data\window-profile`), and if neither
can open, to your normal browser, and says why. You can choose the Edge/Chrome window yourself in
**Settings → How Paper Watch opens on this computer**.

### Make a proper installer (PaperWatch-Setup.exe)

Once Python is on the computer (see above), double-click **`Build PaperWatch.exe.bat`**. It takes
3–5 minutes. If needed it also fetches Inno Setup, the free tool that makes Windows installers
(Windows may ask for permission once). It creates:

- **`PaperWatch-Setup-<version>.exe`**: the installer. Copy this one file to any Windows
  computer; no Python needed there. It:
  - installs Paper Watch for your user account (no administrator password),
  - adds it to the Start Menu, optionally the Desktop, and optionally "start when I sign in",
  - offers to bring over the papers, summaries, PDFs and settings from the Paper Watch folder you
    used before (it suggests the folder it was built in; the old folder is left untouched),
  - adds **Paper Watch** to Windows **Settings → Apps**, with an uninstaller.
- `PaperWatch-windows.zip`: a portable copy that runs without installing (unzip, double-click
  `PaperWatch.exe`).

Where the installed Paper Watch keeps things:

| What | Where |
|---|---|
| Program | `%LOCALAPPDATA%\Programs\Paper Watch` |
| Paper list, summaries, settings, log | `%LOCALAPPDATA%\PaperWatch\data` |
| Renamed PDFs | `Documents\Paper Watch library` (or the folder you set in Settings) |

**Updating:** run the new `PaperWatch-Setup-<version>.exe`. It closes the running Paper Watch,
replaces the program and keeps your data.

**Uninstalling:** Windows **Settings → Apps → Installed apps → Paper Watch → Uninstall** (or Start
Menu → right-click Paper Watch → Uninstall). It removes the program and its shortcuts, then asks
whether to delete your paper list, summaries and settings too (default: keep them, so installing
again picks them up). Your PDFs in `Documents\Paper Watch library` are never deleted.

Windows may show *"Windows protected your PC"* for the installer, because it isn't signed by a
publisher. Click **More info → Run anyway**.

### macOS: Paper Watch.app

On a Mac, double-click **`Build Paper Watch for Mac.command`** in this folder. The first time,
macOS may refuse to open it: right-click it → **Open**, or open Terminal in this folder and run
`bash "Build Paper Watch for Mac.command"`. It needs Python 3.10 or newer once
(python.org/downloads/macos, or `brew install python`) and takes 3–5 minutes. It creates:

- `dist-mac/Paper Watch.app`, and
- **`PaperWatch-<version>-mac-<chip>.dmg`** to share. Open it and drag **Paper Watch** into
  **Applications**. Build on an Apple-silicon Mac for Apple-silicon Macs (`arm64`), on an Intel
  Mac for Intel Macs (`x86_64`).

On the Mac, Paper Watch lives in the **menu bar** (top right). Its icon opens the window, the PDF
folder and **Open at login**, which is needed for scheduled checks. Closing the window leaves it
running there.

| What | Where (Mac) |
|---|---|
| Program | `/Applications/Paper Watch.app` |
| Paper list, summaries, settings, log | `~/Library/Application Support/Paper Watch/data` |
| Renamed PDFs | `~/Documents/Paper Watch library` (or the folder you set in Settings) |

The first time a colleague opens the app from your `.dmg`, macOS says it can't check it for
malicious software, because it isn't signed with an Apple developer certificate. Click **Done**,
then open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next
to Paper Watch. This is needed only once.

**Uninstall on a Mac:** quit from the menu-bar icon, untick **Open at login** first if it was on,
and drag **Paper Watch** from Applications to the Bin. To also remove your papers and settings,
delete `~/Library/Application Support/Paper Watch`. Your PDFs in `Documents/Paper Watch
library` are yours to keep or delete.

For PDF reports and drafts on a Mac, install MacTeX (tug.org/mactex) or BasicTeX. For AI on a
Mac, Ollama works the same way (ollama.com). Apple-silicon Macs run local models on their
unified memory.

### If Paper Watch doesn't start

Double-click **`Troubleshoot Paper Watch.bat`**. It checks the following, then starts Paper Watch
with every message shown in that window:

- Python and every component
- the WebView2 component and window library that Paper Watch's own window needs, and which window will be used
- the network port
- any copy stuck in the background (which it stops)

Send those messages, or `data\paperwatch.log`, if you need help. If the window itself can't open,
Paper Watch opens in your web browser instead and tells you why; it never fails silently.

## Start in a web browser instead

**Windows:** install Python 3.10+ (tick "Add to PATH"), then double-click `start_windows.bat`.
**Linux / macOS / WSL:** `./start_linux_mac.sh`

The first start installs everything into a local `.venv`. The dashboard opens at
http://localhost:5055. **Keep the window open**: scheduled checks run while the app runs.
If the computer was off at check time, the missed check runs as soon as the app starts.

## First-time setup (in the app)

1. **Settings**
   - your email (used for polite access to Crossref and Unpaywall)
   - the **AI model**. The default is **Ollama** (free, runs on your own computer): install it from
     ollama.com, pull a model, then click **Find models**. Claude (paid API key) or any
     OpenAI-compatible server can be chosen instead. Without any AI model the app still finds,
     filters by keyword, downloads and files papers; it just doesn't read or write for you.
   - **Elsevier API key** if any watched journal is on ScienceDirect. ScienceDirect blocks
     automated page downloads, but its official API returns full PDFs to subscribed institutes.
     Get a free key at https://dev.elsevier.com. A Wiley TDM token is optional.
2. **New watch**
   - **Journals:** search by name; Crossref fills in the ISSN.
   - **Topic keywords** (optional): filters unrelated papers out of broad journals.
   - **Summary focus:** what you want the summary to emphasise.
   - **Details to extract:** any details you want pulled out of each paper,
     e.g. *method, material or system, test conditions, sample size*.
   - **Schedule:** daily, weekly, or manual only.
3. Click **Check now** for the first run. It looks back over the period you chose.

## Accessibility and shortcuts

- **Keyboard:** Tab moves through everything, including paper titles and the citation map. Enter
  opens a paper. **/** jumps to the search box and **Esc** closes menus.
- **Text size:** use **A− / A / A+** at the bottom of the sidebar. The size is remembered on this computer.
- **Phone or narrow window:** the menu moves behind the **☰** button.
- **Screen readers:** all controls are labelled, and progress messages are announced. The app
  passes an automated WCAG 2.1 AA check (axe-core) on every view and dialog.
- **System settings:** high-contrast and reduced-motion preferences are followed automatically, and
  dark mode follows the system.

## Using it

- Click a paper's title to open its details: your extracted fields, key findings,
  methods and limitations. Opening a paper marks it read.
- **Needs PDF** tab lists papers the app couldn't download. Use **Publisher page ↗**
  to get the PDF in your browser, then **Upload PDF**; it is re-summarised from the full text.
  Papers without a PDF are retried automatically on the next two checks.
- **Filtered out** tab shows what screening rejected, so you can sanity-check it.
- **⋯ → Export to CSV** opens in Excel with one column per extracted detail.
- **⋯ → Re-summarise all** after you change the fields or the focus.

## My research (start here)

**Tools → My research.** Write about your study in your own words: problem, geometry, fluids,
conditions, methods, findings so far, and what you need from the literature. Then click
**Build checklist**. The agent produces:

- a **checklist of what to look for in a paper**, each item with what exactly to find
  (quantities, units, conditions) and why it matters for your study
- **comparison-table columns** extracted from every paper
- **search keywords** and **rules for judging relevance**

Everything is editable. From then on every paper is read against the checklist, and its card shows:

- **How it relates to your study**, with a relevance score and what to use it for
- **Your checklist**: which items the paper reports, with the values found

**Research summary** on any paper writes a detailed digest for your study, covering:

- why it matters, and a set-up and conditions table
- all relevant data with units and the figure each value comes from
- mechanisms, methods, limitations, the checklist, and what claims it can support

Use **Re-read existing papers with this checklist** after changing it (one API call per paper).
The writing studio also uses your study description as background.

## Search all journals

**Tools → Search all journals.** A topic search across every journal (OpenAlex):

- **Years:** type the from/to years.
- **Scoring:** results are scored against your research, then ranked with extra weight on
  **recent studies** and **Q1 journals**. The sliders re-rank instantly.
- **Q1 only:** tick it to drop everything else.
- **Adding:** tick results and choose **Add, download & read** to pull them into a watch.

The Library has the same ranking under **Best match (relevance + recent + Q1)**.

**Q1 data:** quartiles come from SCImago Journal Rank. In **Settings → Journal quartiles** click
**Download automatically**. If SCImago blocks that, open scimagojr.com/journalrank.php, click
**Download data**, and upload the CSV.

## Publication years in a watch

Each watch takes optional **from / to years**. With a start year, the first check collects
everything those journals published in that range. Screening keeps the relevant papers, so
expect a longer first run. Later checks only add new papers inside the range.

## Use it from your phone (Android or iPhone)

Paper Watch runs on the PC; your phone opens it in Chrome, with the same features: check now,
pause/stop, read summaries, star papers, open PDFs, research summaries and the writing studio.

1. On the PC: **Settings → Phone access**. Type a PIN (at least 6 digits), click **Set PIN**, and
   tick **Let my phone connect**.
2. Scan the QR code with the phone's camera (or type the address shown, e.g.
   `http://192.168.1.20:5056/`) and enter the PIN. The phone stays signed in for a year.
3. In Chrome's ⋮ menu, choose **Add to Home screen**. Paper Watch now has its own icon.
4. The first time, Windows asks whether Paper Watch may use the network: tick **Private** (and
   **Public** on the institute network), then **Allow**.

**Phone shows nothing or keeps loading?** Settings → Phone access lists the fixes. Most often Windows Firewall blocks it:
click **Allow through Windows Firewall** and answer Yes. Open `http://<address>/ping` on the phone to test the connection;
keep the phone on the same Wi-Fi with mobile data off. Institute Wi-Fi often blocks devices from seeing each other; use Tailscale there.

**Away from that Wi-Fi (on mobile data, or home ↔ institute):** install the free **Tailscale**
app on the PC and on the phone, signed in with the same account. Settings then shows a
*through Tailscale* address that works from anywhere. For a full-screen app with no address bar,
run `tailscale serve --bg 5056` once on the PC and use the `https://…ts.net` address it shows.

**Safety:** the phone door (port 5056) only opens when you tick the box, and every request
through it needs the PIN. After 5 wrong PINs it locks for 5 minutes. A phone can't see your API
keys, quit Paper Watch or change the PIN. **Sign out all phones** (or setting a new PIN) signs
every phone out.

## Find on one computer, download on another (download lists)

A computer **without** journal access can still find papers: watches and **Search all journals**
match titles, abstracts and keywords without logging in to any journal. To download what it
found on a computer **with** access (the institute):

1. On the computer without access: open a watch, then **⋯ → Download list (CSV)… → Papers
   without a PDF** (or **All relevant papers**). In **Search all journals**, use
   **Download list (CSV)** for all results, or tick some and use it in the bar at the bottom.
2. The CSV holds each paper's DOI, title, authors, journal, year, relevance, the keywords it
   matched, its DOI link, likely direct PDF links (open-access copies first, then the publisher's
   PDF address) and its abstract. It opens in Excel too.
3. Bring the file to the institute computer (USB, email, cloud drive). In Paper Watch there:
   **Import → Download papers from a list → Choose the CSV file…**, pick a watch (or a new one,
   checked only when you click Run), and **Add and download**.
4. Each paper is downloaded through the institute's access, one at a time with a pause, and filed
   with its readable name. Ones that can't be downloaded go to `_Papers to download manually.txt`.
   **Stop downloading** halts it; importing the same list again only retries the missing ones.

DOI lists exported from Scopus, Web of Science or Zotero work too: any CSV with DOIs. Papers with
only a DOI are looked up on Crossref for their title, authors and journal. With two-computer sync
set up, the PDFs then travel back to your AI computer on their own; otherwise bring them back and
use **Import my PDFs** there, which matches them to the papers by DOI.

## How papers are selected

Every new paper gets a relevance score from 0 to 10, judged from its title and abstract against
the watch's keywords and request **and** your **My research** description. Papers below the
watch's **minimum relevance** (Edit → slider) are moved to **Filtered out** and never downloaded.

- If the AI can't score a paper (the model times out or answers oddly), the paper is **not**
  downloaded. It shows *Not screened yet* and is scored at the next check.
- On the institute computer (no AI) a keyword filter runs first: the watch's own keywords when it
  has them, otherwise the search phrases from My research. The home computer's AI then scores
  what got through.
- **Without AI at all** (the institute computer, or no model set up), both watches and **Search all
  journals** still work: watches keep only papers matching your keywords, and search results are
  ranked by how well each title and abstract covers your search words. Rare, specific words count
  more than common ones, words in the title count extra, and so do whole phrases. AI scoring only
  makes the ranking finer.
- If the AI model isn't reachable (Ollama not running, or the model not installed), the check
  says so in **Run history** and uses your keywords instead of keeping everything.
- A first check over a range of years asks OpenAlex for the journal's papers whose **title or
  abstract** matches your keywords, across all the years you chose (most relevant first). If
  OpenAlex is unavailable, Crossref's title search is used instead.
- Keyword matching always reads the **abstract as well as the title**. Abstracts missing from
  Crossref are fetched from OpenAlex, 50 papers per request.
- **⋯ → Re-check relevance…** scores the papers already in a watch, e.g. after you change the
  keywords, My research or the minimum. Starred, imported and kept papers are never dropped.
- **Filtered out → Keep anyway** brings a paper back for good; it's downloaded at the next check,
  on both computers.

## Pause, resume or stop a check

While a check runs, **Check now** turns into **Pause** and **Stop**:

- **Pause** holds the check after the current step, for example to free the institute network or
  the graphics card for a while. **Resume** carries on from the same paper.
- **Stop** ends the check after the current step. Nothing found so far is lost: the next
  **Check now** (or the scheduled check) picks up the papers that were not yet downloaded or read.

A paper that the AI model is already reading finishes first, so pausing or stopping can take up to
a minute with a local model. A stopped check shows as "stopped by you" in **Run history**.

## PDF library

Every downloaded or uploaded PDF is saved as `Firstauthor_et al.(year)_Title.pdf` (single-author
papers as `Firstauthor(year)_Title.pdf`). It goes in `data/library/<watch name>/` by default; set
your own folder in **Settings → PDF library folder**, then click **Move existing PDFs into this
folder now**. If you move the app folder, the app finds its PDFs again by file name.

### Papers the app could not download

When a journal won't give the app a PDF (no subscription, no Elsevier API key, a login page or a
captcha), the paper is still listed with its abstract and a **Needs PDF** tag. Your browser on
the institute network usually *does* have access, so fetch those by hand:

1. Open the **Needs PDF** tab and click **Open next 10 in browser**. The next ten papers open as
   tabs in your normal browser (the one with the institute login), not in the app window.
2. On each page, click the journal's **Download PDF** button. Save as usual; the file name
   doesn't matter.
3. Within a minute, Paper Watch spots each PDF in your **Downloads** folder, matches it to its
   paper by DOI or title, moves it into the library with the readable name and reads it. Any
   other file in Downloads is never touched, and only PDFs from the last 14 days are looked at.
   Click **Check for new PDFs now** to do it straight away.

Keep to ten at a time: publishers such as Elsevier can block the whole institute's access when
they see many papers downloaded very fast.

To turn the Downloads pickup off, or to point it at another folder, see **Settings → Pick up PDFs
I download in my browser**.

The library folder also holds:

- `_Papers to download manually.txt`: every such paper, grouped by watch, with authors, journal,
  year, its `https://doi.org/...` link and why the download failed. It is rewritten after every
  check and every sync.
- `_Inbox - put PDFs you downloaded here`: another place to drop PDFs, for example ones a
  colleague sends you. PDFs the app cannot match stay there and are listed at the bottom of the
  text file; add those with **Import my PDFs**.

## Two computers: the AI chooses, the institute downloads

Install Paper Watch on both computers, then set **Settings → This computer is used for**:

| | Institute computer | Home computer (AI) |
|---|---|---|
| Setting | **Finding & downloading only** | **Reading & writing with AI** |
| Does | downloads the papers the AI chose, through the institute's access; PDF library; citation links | finds new papers in your journals (Crossref and OpenAlex need no journal login), lets the AI judge each one, reads the PDFs, reports, writing studio |
| Never | uses an AI model or searches with a keyword filter (by default) | downloads from publishers |

**How a paper travels.**

1. The home computer checks your journals on schedule and the AI scores every new paper against your
   watch and *My research*. Papers below the cut-off are dropped there, so off-topic papers never reach
   the institute.
2. The chosen papers that still lack a PDF are written to a **download request** (a CSV file with DOI,
   title, links, relevance and the watch): `<sync folder>\requests\from-<computer>.csv`, and also
   `_Papers for the institute to download.csv` in the home computer's PDF library.
3. The institute computer reads every request file each hour and at each scheduled check. For each paper it
   first looks in its PDF library (matched by title), links the PDF if it is already there, and otherwise
   downloads it through the download guard. Failures go on the manual-download list after three tries.
4. The PDFs travel back through the sync folder, and the home computer reads them.

**Without a sync folder,** carry `_Papers for the institute to download.csv` by USB or email and drop it into
the `_Download requests` folder in the institute computer's PDF library.

**Options.** On the institute computer, *Which papers should this computer download?* can be switched to
*Find papers here with my keywords* (the old behaviour, without AI). On the home computer, untick
*Look for new papers here and let the AI choose them* to only read what arrives. Both Settings panels show the
request status and have a button to write or process the request now. If the AI model is not available on
the home computer, it doesn't look for papers at all (rather than letting unscreened ones through).

**Sync folder.** On both computers, in **Settings → Sync between two computers**, enter the same
folder:

- **Cloud (easiest):** install *Google Drive for desktop* (or OneDrive / Dropbox) on both
  computers and sign in with the same account. Settings lists the cloud folders it finds; click
  **Use this** next to Google Drive on each computer. That creates and uses
  `My Drive\PaperWatchSync`, so both computers point at the same place. Optionally right-click
  that folder in Explorer → *Offline access → Available offline* so PDFs are always local.
- **USB drive:** e.g. `E:\PaperWatchSync`. Plug it into each computer in turn and press **Sync now**.

With **Sync automatically** on, Paper Watch syncs at start-up, after every check and every
30 minutes.

On the home computer, **read newly synced papers automatically** screens and reads whatever
arrived, then sends the summaries straight back.

Sync merges in both directions, paper by paper. Nothing is overwritten:

- **PDFs** are copied once and filed with readable names.
- **Summaries:** a full-text summary beats an abstract-only one.
- **Read marks:** read on either computer means read on both.
- **Stars:** the latest change wins.
- **Checklist:** the "My research" checklist (and its keywords, which drive the institute's filter)
  travels too.
- **Deletions:** deleting a watch on one computer deletes it on the other.
- **Settings** stay on each computer.

Don't copy the whole `data` folder between computers; that *would* overwrite one with the other.

### Ollama on the home computer

1. Install Ollama from ollama.com, then in a terminal run e.g. `ollama pull qwen2.5:14b`
   (or `llama3.1:8b` on a smaller graphics card).
2. **Settings → AI model → Ollama**, click **Find models**, pick the model and click **Test**.
3. **Context window:** 32k tokens fits a whole paper. If Ollama runs out of memory, Paper Watch
   says so; choose 16k or a smaller model.

4. **Model for writing (optional):** reading hundreds of papers needs a fast model; writing a
   few paragraphs benefits from a bigger one. Pick it in **Settings → Model for writing** (for
   example `qwen3:30b` with `qwen3.5:9b` for reading). The writing studio, report synthesis,
   style analysis and the research checklist then use it automatically; leave it on "same as
   reading model" to use one model for everything.

Local models are slower than Claude: reading a paper can take a minute or more, so a big batch
runs for a while in the background.

## Import PDFs you already have

**Tools → Import my PDFs.**

1. **Choose the folder.** In the desktop app use **Choose folder…**; in a browser, paste the path or
   use **Upload a folder**. Sub-folders are included if you like.
2. **Find and identify PDFs.** Each file is identified:
   - from the DOI printed on its first pages, via Crossref
   - otherwise by matching its title
   - otherwise by having the model read the first page

   Papers you already have, exact copies, scanned images (no text) and broken files are flagged.
   Nothing is changed yet.
3. **Import.**
   - **Where they go:** into a new collection, or into an existing watch.
   - **How they're stored:** **copied** into your PDF library as `Firstauthor_et al.(year)_Title.pdf`
     (originals untouched), or **left where they are**.
   - **Reading:** optionally read against your research checklist (one API call per paper).
   - **Folder watching:** tick **Keep watching this folder** and PDFs you add to it later are
     imported at each daily check.

Imported papers then work like downloaded ones: summaries, checklist, research summaries, reports,
citation map and writing studio. Scanned PDFs are stored but can't be read (they have no text).

## Selecting papers

Tick the box on any paper card. A bar appears at the bottom with **Report**, **Write** and
**Map**, which use just those papers. **+ all shown** ticks everything in the current filter,
so a search followed by **+ all shown** selects a topic.

## Reports (LaTeX + PDF)

Without an AI model, a report is still made (the table of papers, their abstracts and the
reference list); only the written synthesis is left out, and the app says so.

**Tools → Reports → New report**, or **Report** on a selection. Each report contains:

- an optional **synthesis** relating the studies: themes, agreements, contradictions and
  open questions, all cited
- a **comparison table** of your extracted details, one row per paper
- **per-paper sections**: summary, key findings, methods and limitations
- a **bibliography**, with BibTeX fetched from each DOI

You can download `main.pdf`, `main.tex`, `refs.bib` or a `.zip` to upload to Overleaf.

PDFs need LaTeX on the computer: **MiKTeX** (Windows) or **TeX Live** (Linux/macOS).
Without it you still get the `.tex`/`.zip`.

## Citation map (ResearchRabbit-style)

**Tools → Citation map → Update citations** fetches each paper's references and the papers
that cite it from OpenAlex. On the map:

- **Teal:** your papers, linked by their citations of each other (arrow = cites).
- **Amber, earlier work:** papers that several of yours cite, typically the foundational
  references you may be missing.
- **Purple, later work:** new papers citing several of yours.
- **Network / Timeline:** the timeline view lays papers out by year, showing how a line of
  work developed.
- **Clicking a paper** shows what it cites and what cites it. **Add to watch…** pulls a
  suggested paper into your library, then downloads and summarises it.

Scheduled checks add references for new papers automatically. Click **Update citations**
now and then to refresh the later-work suggestions; the app also re-fetches them after 30 days.

## Writing studio (JFM or Physics of Fluids)

Choose **JFM baseline** or **Physics of Fluids baseline** as the style, or a style learned from
real papers. In **Styles…**, pick the journal, upload some of its PDFs, then click **Analyse**.

| | JFM | Physics of Fluids |
|---|---|---|
| Spelling | British | American |
| Citations | `\citet` / `\citep`, author–year | `\cite`, numbered in citation order |
| Cross-references | "figure 3(a)", "§ 2", "(2.1)" | "Fig. 3(a)", "Sec. II", "Eq. (5)" |

For the exact reference style, drop the journal's `.bst` file into `data/jfm/` or `data/pof/`.

1. **Styles… → Learn the style from real JFM papers.** It uses the JFM papers in your
   library that have PDFs, plus any JFM PDFs you upload there. It analyses up to 12 of them
   (section structure, how introductions build the argument, how prior work is woven into
   sentences, notation, cross-referencing, tense, hedging) and writes a style guide you can
   edit. A baseline guide built from JFM's author instructions is included.
2. Choose papers, a section type (introduction, literature review, discussion against the
   literature, abstract, conclusions, related work, custom) and describe **your** study and
   results.
3. **Relate studies & write** first maps how the studies connect: themes, which builds on
   which (using the citation links), where they agree, where they contradict and why, and gaps.
   It then writes LaTeX in the chosen style with `\citet`/`\citep`.

Safeguards:
- It cites only papers in your library. Any other citation key is flagged.
- Places that need your own data are marked `\todo{…}` in red.
- Papers read from the abstract only are listed in the warnings.

Edit in the LaTeX tab and recompile, or download `body.tex` + `refs.bib` and paste them into
the JFM template. For the exact JFM reference style, put `jfm.bst` from the
[JFM LaTeX template](https://www.overleaf.com/latex/templates/jfm-latex-template-for-journal-of-fluid-mechanics/kwtjmcdxxwpw)
into `data/jfm/`; reports and drafts then use it.

**Before submitting:** check every sentence and citation against the papers. JFM requires that
AI-generated text is declared, with the tool and how it was used, in the Acknowledgements.

### Your vision for the paper (optional)

In the writing studio, open **My vision for the paper** and describe how you want your paper to
read: the storyline, the key message, what to emphasise, tone, structure, words or phrases to
avoid. Click **Save my vision**. Every draft, and the synthesis in reports, then follows it on top
of the journal's style:

- it steers how the studies are grouped and ordered before writing, and
- where your vision and the journal's general conventions differ, your vision wins. It never
  overrides the journal's hard requirements, and the rule that only real papers are cited and
  nothing is invented stays in force.

Untick **Follow my vision in this draft** (or in **New report**) to write without it.

### Any other journal's style

Besides JFM and Physics of Fluids you can add any journal, then use its style in the writing
studio and in reports.

1. **Writing studio → Styles… →** in the journal list choose **＋ Add a journal…**. Give its name,
   author–year or numbered citations, British or American spelling, and (optional) paste the rules
   from its *Guide for authors* page. Optionally name its LaTeX class, e.g. `elsarticle` with
   `preprint,12pt` for Elsevier journals.
2. **Upload sample PDFs** of 5–12 papers from that journal (or have them in your library).
3. **Also study these details:** list anything you want checked, one per line, e.g.
   *figure captions (numbering, capitalisation, sub-figure labels)*, *table titles*,
   *section heading style*, *how units are written*, *reference list format*. Each sample paper is
   checked for every detail, and the style guide gets a section **"Details you asked about"** with
   the journal's convention and a short example pattern. (Fonts and page layout aren't visible in
   the text; they come from the journal's LaTeX template.)
4. Click **Analyse**. The learned style appears in the **Style** list of the writing studio and in
   the **Journal style** list of **New report**. You can edit the style guide by hand.
5. Optional: **LaTeX template files** — add the journal's `.cls`, `.bst` or `.sty` files from its
   website. Drafts are then typeset in the journal's own class and reference style. If the class
   doesn't compile, Paper Watch falls back to a plain layout and tells you.

Reports written in a journal style use that journal's way of writing, its citation style and its
`.bst`, but keep a readable one-column layout for the comparison tables.

## Start automatically (optional)

- **Windows:** Task Scheduler → Create Basic Task → *When I log on* → Start a program →
  `start_windows.bat`.
- **Linux:** add `@reboot cd /path/to/paper_agent && ./start_linux_mac.sh` with `crontab -e`.

To let labmates open the dashboard, run `python app.py --host 0.0.0.0` and share
`http://<this-pc-ip>:5055`. There is no login, so only do this on a trusted network.

## Data

Everything lives in `data/`: `papers.db` (SQLite), `pdfs/`, and `settings.json`, which holds
your API keys in plain text. Copy the folder to back up or move the app.

Paper Watch also keeps its own safety copies: once a day it saves the paper list to
`data/backups/papers-YYYY-MM-DD.db` and keeps the last 7 days. To go back to one, quit Paper
Watch, copy that file over `data/papers.db`, and start it again. (PDFs are not in these copies;
they stay in your PDF library folder.)

## Downloading responsibly (the download guard)

Publishers can suspend a whole institute's access when they see many papers downloaded quickly. Every PDF
download in Paper Watch (scheduled checks, Check now, download lists, papers added from search or the citation
map) passes through a download guard, set in **Settings → Safe downloading**:

| Setting | Default | What it does |
|---|---|---|
| Seconds between papers from one publisher | 20 | Minimum gap, plus a random extra of up to half, so downloads don't arrive like clockwork |
| Papers per batch / rest after each batch | 10 / 5 min | After a batch, everything rests for a few minutes |
| Papers per publisher per day | 80 | Elsevier, Wiley, AIP, Springer … are counted separately (by DOI prefix) |
| Papers per day in total | 250 | Across all publishers |
| If a publisher pushes back, leave it for | 6 h | A "too many requests" answer, or a captcha / robot-check page twice, pauses that publisher; the others carry on |

Papers held back are never lost: they wait and are downloaded at the next check (or the next day). Run history
says when and why. Before a download list or a large "Add, download & read" starts, Paper Watch shows how long it
will take. Settings shows today's count per publisher, any publisher that is paused (with **Resume now**) and
recent events. Pause and Stop work during the rests too.

Also: the app checks only journals you chose and pauses between requests (3 s by default). Don't point it at many
journals with long look-back periods, and ask your library if you need large-scale text mining.

---

## Command-line literature search (`agent.py`)

A one-off topic search across OpenAlex, arXiv and Semantic Scholar, with no schedule.
It writes a synthesised review with citations:

```bash
python agent.py --topic "heat transfer in microchannels" \
  --request "How do thermal effects change cavity length vs water?" \
  --fields "method, working fluid, test conditions" --year-from 2010
```

Output goes to `runs/<topic>/`: `review.md`, `extractions.csv`, `pdfs/`.
Use `--pdf-dir` to include PDFs you already have.
