# Educational Research Digest

A free tool that runs on GitHub to feed the Facebook Page and Group **Educational Research Digest**:
a weekly scan of top education journals, a pick list with proposed days, drafted posts with a
branded crimson photo, custom posts for events, a twice-monthly call-for-papers scan, an editing
site (the Studio). Captions are written by your own Claude (through Claude Code, on your Claude
plan) when the `CLAUDE_CODE_OAUTH_TOKEN` secret is set, and from the paper's abstract otherwise.
You post to Facebook yourself: copy the text, download the photo, then mark the post as posted.

Author: Anh-Duc Hoang (A.-D. Hoang). Paper data: [OpenAlex](https://openalex.org) (CC0) and Crossref.

## How a week runs

1. **Monday 08:00 Vietnam time** the *Weekly scan* Action reads papers published in the last 14 days
   in `config/journals.yaml`, adds 2 well-cited older papers, skips anything already shared, and
   proposes publish days (Mon, Tue, Thu, Fri, Sat at 20:00; `config/settings.yaml` → `schedule`).
2. In the **Studio** (GitHub Pages) you tick the papers for the week, adjust the days and press
   *Confirm picks*. Unticked papers go to the **Backlog**.
3. The *Build drafts* Action writes a title, a 200–400 word introduction, hashtags and a framed
   photo for each pick.
4. You edit, swap the photo (next photo or plain card), and approve. The photo always shows the paper's full title.
5. On the day, use *Copy text* and *Download photo*, post on the Page and Group yourself, and press
   *Mark as posted*, so the paper is never suggested again.

Other Studio tabs: **Find papers** (OpenAlex search by keywords, journal and year; DOI lookup),
**Custom post** (events, webinars, workshops, calls for papers in the same frame, with a live photo
preview and your own photo), **Calls for papers** (open calls by deadline; one click makes a custom
post), **Shared** (every DOI already posted; the scan skips these).

## Background jobs (GitHub Actions)

| Workflow | When | What it does |
| --- | --- | --- |
| `scan.yml` Weekly scan | Mondays 01:00 UTC (08:00 Vietnam) | Pick list for the week |
| `cfp.yml` Calls for papers | 1st and 15th, 01:00 UTC | Reads `config/cfp_sources.yaml`, records calls and deadlines in `data/cfp.json` |
| `drafts.yml` Build drafts | After each Studio save | Captions and framed photos |
| `check-claude.yml` Check Claude | When you run it | Asks Claude for one sentence to show the token works |
| `pages.yml` Studio site | After any change | Publishes the Studio to GitHub Pages |

## Setup (once)

1. Push this folder to the public repository (here `anhduchoang/ERD-Poster`; the Studio is then at
   https://anhduchoang.github.io/ERD-Poster/). Under **Settings → Pages**, set *Source* to
   *GitHub Actions*. Under **Settings → Actions → General → Workflow permissions**, choose
   *Read and write permissions*.
2. Repository secrets (**Settings → Secrets and variables → Actions → New repository secret**):

   | Secret | Purpose |
   | --- | --- |
   | `CLAUDE_CODE_OAUTH_TOKEN` | Made on your computer with `claude setup-token`; your Claude then writes the captions |
   | `OPENALEX_API_KEY` | Optional free OpenAlex key, 10× the keyless daily allowance |

3. Create a fine-grained personal access token limited to this repository with *Contents: read
   and write* and *Actions: read and write*. Open the Studio, go to **Settings**, enter
   `owner/repository` and the token. It is stored only in that browser.
4. Run **Actions → Weekly scan → Run workflow** once to fill the first week.

Because the repository is public, anyone can read the drafts, the pick lists and the data files.
The secrets (Claude token, your GitHub token) are never in the repository or the logs.

### Claude captions

1. On a computer with Claude Code, run `claude setup-token` in a terminal. It opens your browser to
   approve, then prints a token that lasts one year. It needs a Claude Pro, Max, Ultra, Team or
   Enterprise plan; the captions use that plan's usage (about one short request per post), not
   separate API billing.
2. Save it as the repository secret `CLAUDE_CODE_OAUTH_TOKEN`.
3. Run **Actions → Check Claude → Run workflow**. It should print `Claude answered: yes`.

Claude gets a fixed prompt with only the paper's title, authors, journal and abstract, has no tools
(it cannot read files or run commands), and is told not to add any claim that is not in the
abstract; still check numbers before approving. If the token is missing or expired, or the answer is
too short or too long, the template writer is used, so a draft is always made. Set
`writing.provider: template` to switch AI off. Renew the token once a year the same way.

## Photos

1080 × 1350 px, crimson frame (#9E1B32), yellow title (#FFD23F), white text, Be Vietnam Pro (SIL OFL).
The paper's full title is always printed in the frame: long titles get a smaller font and a
shorter picture, and nothing is cut off. The picture inside is, in order: an open-licensed photo
(CC0, public domain, CC BY, CC BY-SA) from Wikimedia Commons or Openverse whose title or tags match
the paper's topic and show education; an open-licensed abstract painting from Wikimedia Commons that
fits the topic; or a plain crimson card. Photos of buildings, off-topic subjects and snapshots of the
paper itself are never used, and no picture is used for two posts. To keep out AI-generated pictures, the search drops files in
Commons "AI-generated" categories, files whose title, tags or description name AI image tools, and
Commons files with no camera data uploaded since 2022; Openverse is limited to its Flickr and
Wikimedia sources. Check every photo before approving; the credit line names author, licence and source.

## Repository layout

| Path | What it is |
| --- | --- |
| `config/settings.yaml` | Schedule, scan size, focus keywords, writer, brand colours |
| `config/journals.yaml` | The 30 journals scanned (ISSN-L) |
| `config/cfp_sources.yaml` | Pages read by the call-for-papers scan |
| `erd/` | Python package: `scan`, `cfp`, `writer`, `images`, `drafts`, `cli` |
| `site/` | The Studio (plain HTML, CSS and JavaScript) |
| `data/library.json` | Every paper, custom post, draft, status and date |
| `data/cfp.json` | Calls for papers found, and pages that could not be read |
| `images/` | Framed photos; `images/uploads/` holds your own photos for custom posts |
| `.github/workflows/` | The five workflows above |
| `extras/mac/` | Installer for running the same tool on a Mac instead |

## Running locally

```bash
pip install -r requirements.txt
python -m erd scan
python -m erd draft
python -m erd cfp
python -m erd add-doi 10.xxxx/yyyy --to week
python -m erd suggest "mathematics anxiety" --from-year 2020 --save
```

## Costs

GitHub Actions and Pages are free for public repositories. OpenAlex, Crossref, Wikimedia Commons
and Openverse are free. Captions use your Claude plan's usage through the token.
