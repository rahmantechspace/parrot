# The Parrot website (heyparrot.app)

A static site: plain HTML, one stylesheet, one small script. No build step, no framework, no tracking, and
nothing loaded from another company (the fonts and images are in `assets/`).

| File | What it is |
|---|---|
| `index.html` | The landing page |
| `privacy.html` | The privacy page |
| `404.html` | Shown for an address that does not exist |
| `assets/styles.css` | All styling; the colours and fonts are the tokens at the top |
| `assets/app.js` | The typing demo, the light / dark switch, the notch |
| `_headers` | Security and caching headers, read by Cloudflare Pages |
| `CNAME`, `.nojekyll` | Only used if the site is hosted on GitHub Pages |

## Look at it on your computer

    cd website && python3 -m http.server 8080      # then open http://localhost:8080

## Put it online: Cloudflare Pages (recommended)

The domain's DNS is already at Cloudflare, and Cloudflare Pages can publish this folder even while the
repository is private.

1. Cloudflare dashboard → Workers & Pages → Create → Pages → Connect to Git → pick this repository.
2. Build settings: framework preset **None**, build command **empty**, build output directory **`website`**.
3. Deploy. The site appears at an address ending in `.pages.dev`; check it there first.
4. In the Pages project: Custom domains → Set up a domain → `heyparrot.app`. Cloudflare creates the DNS
   record itself.
5. Remove what was set up for the temporary forward: the Redirect Rule to GitHub and the placeholder `A`
   record (`192.0.2.1`). The custom domain replaces them.

After that, every push that changes `website/` is published automatically.

## Or: GitHub Pages

Needs the repository to be public. Settings → Pages → deploy from a GitHub Actions workflow that uploads the
`website` folder, custom domain `heyparrot.app`. In Cloudflare DNS, four `A` records for `@`
(`185.199.108.153`, `.109.153`, `.110.153`, `.111.153`) with the proxy **off**, and no redirect rule.

## Before it goes live

- **Download buttons** point at `github.com/rahmantechspace/parrot/releases/latest`. They work once the
  repository is public and a release exists.
- **Every claim on the page is something the app does today**, taken from the code and the checklist. When a
  feature changes, change the page: the shortcuts, the provider list, the thirteen languages, the eight quick
  actions, the system requirements and the privacy lists are the parts most likely to move.
- The examples in the demo are real results from Parrot's own prompts, shortened. Keep them real.
- No em dashes or en dashes in the copy, as in the app.

## The parrot on the page

One bird lives on the whole site (`assets/app.js`, "the parrot on the page"). It perches on the hero window; once
that has scrolled away, its nest slides in at the top right. Every few seconds it flies over the page with its
wings beating, eats seeds that land on a card, or catches a bug walking along one, then goes home.

- It sits in a layer that never takes a click, so it cannot get in the way of a link or a button.
- A scroll or a resize ends whatever it is doing and sends it home.
- Visitors who asked their system for reduced motion get the still bird on the hero and nothing else.
- "Let it rest" in the parrot section stops it, and the choice is remembered in the browser.
- The script is one shared function: give new variables their own names. A counter shared by accident between
  the hero demo and the parrot once froze the parrot mid-flight.

## Where the pictures come from

- **The app's windows** (`ui-home`, `ui-styles`, `ui-menu`, `ui-answer`) are rendered by Parrot's own interface code
  with sample data, the way the tests render it. They are the real windows, so redo them when the interface
  changes.
- **The nest and the bugs** are drawn by the same code that draws them in the app (`frontend/parrot/nest.py`,
  `critter.py`). **The parrot's poses** are the app's artwork from `src/parrot/assets/poses/`.
- **The before and after examples** are written by hand from what Parrot does with such requests. Keep them
  to things the app really does: it makes real bullet lists, for example, but it does not make text bold.

## Fonts

Bricolage Grotesque, Instrument Sans and JetBrains Mono, all under the SIL Open Font License, Latin subset,
served from `assets/fonts/`.
