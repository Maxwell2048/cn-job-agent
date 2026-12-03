# UI rules

Rules the web UI follows, so later pages stay consistent. Started 2026-12-02 with the posting
detail page; the other pages only have the new colours and fonts so far.

## Colour has one meaning each

| Colour | Means | Never used for |
|---|---|---|
| Green `--good` | evidence directly supports the requirement; a step finished | decoration, links |
| Amber `--warn` | partly supported; waiting for a person to decide | headings, brand |
| Red `--bad` | no evidence; screened out; failed | emphasis |
| Ink (`--text`, `--muted`, `--faint`) | everything else: text, links, active nav, primary button | |

There is no brand blue. Links are ink with a faint underline. Secondary text is the main ink at
lower opacity, not a separate grey.

## Type

- IBM Plex Sans for Latin letters and digits, then the system Chinese font. Bundled from
  `@fontsource` (latin subset), never loaded from a CDN.
- IBM Plex Mono for machine information only: file references, counts in the chart, run ids.
- Internal ids (R007, E001) are not shown. `fit.tsx` replaces candidate ids in model reasons with
  the source they point at ("个人基本信息 · 学历").

## Motion

Tokens in `styles.css`: `--dur-fast` 140ms (feedback), `--dur-base` 260ms (opening and closing),
`--dur-arrive` 620ms (things arriving), one curve `--ease-out`.

Something moves only when it says something:

- coverage bars grow once to their real share when the page loads;
- requirement rows arrive in reading order;
- a requirement's evidence unfolds when the user opens it;
- only a run that is really running pulses.

Every animation animates *from* a start state; the base style is the final frame. With
`prefers-reduced-motion` the animations are removed and the page is complete.

## Information order on a posting

1. Conclusion: score, one sentence of counts, strengths, gaps, the one question to confirm.
2. Coverage chart by requirement area.
3. Requirements grouped: missing evidence, partly met, met. Required before preferred inside a group.
4. Per requirement, on request: judgement, evidence grouped by source, what is missing, questions,
   the JD sentence.

## Overview introduction (2026-12-02)

The overview opens with an introduction instead of stat cards, told with the user's own data:

1. A concrete headline and the mechanism in one paragraph; the main action is the review queue.
2. A product window replaying the latest strong match: the real steps with their recorded times, six
   of its real requirements arriving in order, one evidence quote unfolding, then the score and the
   coverage bar. The replay restarts every 15 s only while it is on screen and the tab is visible;
   with reduced motion it shows the final frame and never restarts.
3. Four panels, one real example each: a rule rejection with the JD sentence, a reviewer flag, an
   evidence quote, the runs waiting at the checkpoint. Company postings are preferred over job-fair
   announcements as examples.
4. The working area ("你的进度") with the counts as links, then the command line.

The introduction sits on the page background and uses the same tokens as the top bar, so it matches
in both themes; the product window is set apart by a surface step and a hairline, not by colour.
The top bar has a light / dark / follow-system switch (kept in localStorage; without it the page
follows the system).

## Navigation

One slim sticky bar on top (brand, six sections, the waiting count, the theme switch) instead of a
sidebar, so pages get the full width. On phones it wraps to two rows: brand and controls, then the
sections, which scroll sideways if needed.

## Postings list

One row per posting, no table and no card: the score in large type (or a dash), the title with
company, cities and channel, a small coverage bar with the required-condition count, and the status
with its colour. A paused or screened-out posting shows why in one line under its title (the API's
`latest_run.note`, the run's most severe screening flag). The status filters show how many postings
each holds; the list loads once and filters in the browser.

## Runs, collections, campus programmes

The same row pattern as the postings list. Runs and collections: start time and duration in mono on
the left, then the posting (or the collection mode and its search counts) with the reason a run
stopped, the score (or the number of new postings), and the state. Only a run that is really running
pulses. Campus programmes are grouped by sector and read left to right: whether you can apply
(green can apply, amber check first, red the window excludes you), the company and programme, the
graduation window with the reason, then cities, status, deadline and the source link.

## Run and collection pages

Both open like the lists: a breadcrumb, the posting title (or collection mode) as the heading and one
sentence built from the record. A run waiting for you puts the decision first: the reasons with their
JD sentences and the approve / decline buttons, marked with the amber rule. The LangGraph path sits
in a hairline frame; the result is a large score with its coverage bar; each step names the actual
requirement and its verdict instead of an id. A collection shows its counts as a line of numbers, the
saved postings and the agent's tool calls side by side, and the search plan folded into one row per
source (results, how many in target cities, best keywords). Sources are named by company, from the
API's `source_names`.

## Search profile (2026-12-03)

The profile page (画像) is where a new user starts: the overview shows a first-run prompt and the
collection dialog refuses to start until a profile exists. Nothing is prefilled: the example profile
in the repository is one person's IT search, so its roles appear only as placeholder text, next to
non-IT examples. Each topic is one section with a label column (what it is for, in one or two
sentences) and the fields; sections are separated by hairlines, no cards. The two rule lists (role
types not to collect, words the materials never use) start empty, because they are the seeker's own
choices, not product defaults. Saving goes to the local database; `cn-agent profile` replaces it from
`profile.local.yaml`, which the page says next to the save button.
