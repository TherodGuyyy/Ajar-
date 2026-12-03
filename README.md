# Ajar 🚪

**In one sentence:** Ajar checks remote job boards and chosen company careers pages for you, throws away the jobs you cannot
get through the door of, and sends the best of the rest to your Telegram.

## System Architecture Diagram

```mermaid
flowchart TD
    T["⏰ Alarm clock<br/>GitHub Actions, 4 times a day"] --> C["🎬 Conductor<br/>pipeline.py"]
    B["📋 Job boards<br/>Remotive, Jobicy, Himalayas, Remote OK"] -->|"1. collect jobs<br/>(sources.py)"| C
    G["🏢 Company careers pages<br/>listed in profile.json"] -->|"1. collect remote jobs"| C
    C -->|"2. can I apply? how good a fit?"| R["⚖️ Judge<br/>rules.py, safety.py + profile.json"]
    R -->|"scored matches"| C
    C -->|"3. save only new ones<br/>(store.py)"| D[("🗄️ Memory<br/>Supabase")]
    D -->|"jobs still waiting"| C
    C -->|"4. alert me<br/>(telegram.py)"| P["📱 My Telegram"]
    C -.->|"failures, silence, daily health report"| P
```

| Plain words | Industry term | Where |
|---|---|---|
| A translator for each job board | Adapter pattern | `sources.py` |
| Knock again, waiting longer each time | Exponential backoff with jitter | `http.py` |
| Stop knocking on a broken door for a while | Circuit breaker (within one run) | `http.py` |
| Never send the same job twice | Deduplication, idempotency | `models.py`, `store.py` |
| Hand the conductor its tools, so tests can hand it toys | Dependency injection | `pipeline.py`, `app.py` |
| A waiting line for unsent alerts | Outbox pattern, at-least-once delivery | `pipeline.py` |
| A diary a computer can read | Structured JSON logging | `logs.py` |
| "I'm alive" note once a day | Heartbeat | `pipeline.py` |

## How a job gets through

1. **Rejected** if: older than 14 days (feeds only; see below), undated or expired; senior title; restricted to a
   place that excludes Nigeria; contains a blocking phrase such as "US citizens only";
   asks for more than 4 years of experience; or the **title** matches none of your tracks.
2. **Scored** out of 100: title match 50, skills up to 30, open location 15 (EMEA 5),
   beginner friendly 10, fresh 5, minus 20 for 3+ years, minus 10 for far-off hours.
3. Scores of 60 or more are saved. Up to 10 are sent per run, best first. The rest wait.

Ajar reads text with fixed rules, so it can be wrong. Always read the advert yourself.
**Safety warnings** (`safety.py`) flag wording about fees, deposits, cheques, early ID or
bank requests, wallet secrets, chat-app hiring, guaranteed earnings and free email
addresses. They warn only and do not change the score. They read only the advert text from
the feed, not the application page, and can be wrong. **No warning does not mean safe.**
Never pay to apply, and never send ID or bank details to a job you have not verified.

## Setup

You need the GitHub repository and these four **Actions secrets**
(Settings → Secrets and variables → Actions):

| Secret | What it is |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The token @BotFather gave your Ajar bot |
| `TELEGRAM_CHAT_ID` | The number of the chat that receives alerts |
| `SUPABASE_URL` | `https://YOURPROJECT.supabase.co` |
| `SUPABASE_SERVICE_KEY` | The **secret** key (`sb_secret_…`) or legacy `service_role` key. Not the publishable/anon key |

1. Add the files to the repository, keeping the folders shown below.
2. In Supabase open **SQL Editor**, paste all of `schema.sql`, press **Run**.
3. In Telegram, open your Ajar bot and press **Start** (a bot cannot message you first).
4. In GitHub open **Actions → Ajar job search → Run workflow**, choose **doctor**.
   A green tick and a Telegram message mean all connections work.
5. Run it again and choose **run**. After that it runs by itself every 6 hours.

## Files

```
profile.json          what you are looking for (edit this, no code needed)
schema.sql            creates the database tables
requirements.txt      the one outside library
README.md  RUNBOOK.md  .env.example  .gitignore
ajar/                 __init__ app config errors http logs models pipeline rules safety sources store telegram
tests/                __init__ helpers test_rules test_safety test_http test_sources test_new_sources
                      test_web3 test_web3career test_pipeline test_edges
.github/workflows/    ajar.yml (the schedule)   tests.yml (checks every change)
```

## Environment variables

The four secrets above, plus one optional secret, `WEB3CAREER_TOKEN` (web3.career is skipped
without it; see below), and two optional **repository variables**:
`AJAR_PAUSED` (`true` switches Ajar off) and `LOG_LEVEL` (`DEBUG`, `INFO`, `WARN`, `ERROR`).

## Changing what it looks for

Edit `profile.json`. `titles` decides which jobs count, `skills` raises the score,
`min_score` makes it stricter or looser. Matching is on whole words.

**Follow another company** only if its careers page runs on Greenhouse. In an address like
`job-boards.greenhouse.io/canonical`, the last word is the token. Add
`{"token": "canonical", "company": "Canonical"}` to `greenhouse_boards` (at most 10).
Ajar keeps only openings whose location says remote, home based, anywhere, worldwide or
distributed. A location that does not say so is left out, even if the advert text does.
Boards on `job-boards.eu.greenhouse.io` have not been checked, so do not add them yet.

**Companies on Ashby** (many web3 companies): in `jobs.ashbyhq.com/kraken.com` the last part is
the token. Add `{"token": "kraken.com", "company": "Kraken"}` to `ashby_boards` (at most 10).
Ajar keeps jobs marked Remote, skips Hybrid and unlisted ones, and treats a plain "Remote"
location as unclear, so check where you may apply from.

**web3.career (optional):** request a free token at web3.career/web3-jobs-api, then add it as
the Actions secret `WEB3CAREER_TOKEN`. Ajar reads up to 100 remote jobs per run and links each
alert to the job's own `apply_url`, unchanged, as their terms require. Keep the token private
and use it only for Ajar. Without the token this source is simply skipped.

**Pay and safety:** alerts warn when an advert mentions paying only in tokens, asking you to
install software for an interview, connecting a wallet to apply, running their code, trading
your own money, or any fee or deposit. These are warnings, not proof, and no warning never
means safe. Never pay to start work.
When Greenhouse gives no first-posted date, Ajar uses the last-updated date, so an older
advert that was edited can look new.

**Age rule:** feed adverts older than 14 days are rejected. A company-page job is kept at any
age while the page lists it, and its alert warns that it is an older advert. It may be a
long-running talent pool rather than one urgent opening. If it waits more than 14 days in
Ajar's queue, it expires. A job that closes while waiting can still be sent, so check the link.
Database cleanup keeps company-page records, so a job listed for months is not alerted twice.

## Tests

`pip install -r requirements.txt pytest` then `python -m pytest`. No network is used.

## Sources and fair use

Listings come from [Remotive](https://remotive.com), [Jobicy](https://jobicy.com),
[Himalayas](https://himalayas.app), [Remote OK](https://remoteok.com) and company careers
pages read through the [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html)
(Canonical, Remotasks, Consensys, BitGo) and Ashby's public job postings API (Kraken,
Chainlink Labs, Phantom, Uniswap Labs), plus [web3.career](https://web3.career) when you add a
token. CryptoJobsList is left out: its terms bar scraping and its API needs an application.
crypto.jobs is left out because its terms could not be read. Every alert links to the listing and says where it came
from. Ajar is for personal use: do not repost these listings. This choice of sources is for
the personal bot only. It does not clear any of them for the public website.
Remotive and Remote OK feeds run about a day behind their websites.

When something breaks, see [RUNBOOK.md](RUNBOOK.md).
