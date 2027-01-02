# Sightings upload service

The Cloudflare Worker behind **+ Submit a sighting** on the *Coconut: palm
sightings* layer of <https://anglil.github.io/sunshine/>. It lets anyone send a
photo straight from the map, with no GitHub account.

## How a report travels

1. The visitor picks a photo. The map reads its coordinates and capture date
   from the photo's own metadata, then re-saves it as a plain JPEG (at most
   2048 px on the long side) with no metadata at all.
2. The map POSTs that JPEG and the form fields to this Worker's `/submit`.
3. The Worker checks the report (JPEG, coordinates, confirmation ticked, sent
   from the map's origin), strips any metadata left in the JPEG, commits it to
   the repository's `sighting-uploads` branch and opens a `coconut-sighting`
   issue in the same format as the GitHub issue form.
4. The **Coconut sightings** workflow puts the report in the verification
   queue. Committee members (`sunshine/sightings/committee.json`) reply
   `/verify` or `/reject <reason>` on the issue. A verified report goes on the
   map; a rejected one's photo is removed from the uploads branch.

Until the Worker is deployed the form falls back to the GitHub issue form,
where the contributor attaches the photo themselves.

## Limits

- Photos up to 8 MB (the map sends about 0.5–1.5 MB).
- At most 4 uploads an hour per visitor and 20 an hour in total, counted from
  the issues the Worker opened. A visitor is a salted hash of their IP address,
  kept in a hidden comment in the issue; the address itself is never stored.
- A hidden honeypot field silently drops form-filling bots.

Adjust these in `wrangler.toml` under `[vars]`.

## One-time setup

You need three repository secrets (GitHub → this repository → Settings →
Secrets and variables → Actions → New repository secret):

| Secret | What it is |
| --- | --- |
| `CLOUDFLARE_API_TOKEN` | A Cloudflare API token made from the **Edit Cloudflare Workers** template (dash.cloudflare.com → My Profile → API Tokens → Create Token). |
| `CLOUDFLARE_ACCOUNT_ID` | Your Cloudflare account ID, shown on the **Workers & Pages** overview page. |
| `SIGHTINGS_UPLOAD_TOKEN` | A GitHub fine-grained personal access token (github.com → Settings → Developer settings → Fine-grained tokens) with access to this repository only, and **Contents: Read and write** plus **Issues: Read and write**. |

On a new Cloudflare account, open **Workers & Pages** once first, so the
account gets its `workers.dev` subdomain.

Then run **Actions → Deploy sightings upload service → Run workflow**. It:

- deploys the Worker;
- stores the GitHub token as the Worker's `SIGHTINGS_TOKEN` secret;
- creates the `sighting-uploads` branch if it does not exist yet;
- writes the Worker's address to `sunshine/sightings/upload.json`. The map
  reads that file, and switches from the GitHub form to direct upload within a
  few minutes.

The workflow runs again whenever anything in this folder changes. If the
GitHub token expires, make a new one, replace the secret and run the workflow
again.

## Switching it off

Delete `sunshine/sightings/upload.json` and the map goes back to the GitHub
form. To stop the service itself, delete the `coconut-sightings` Worker in the
Cloudflare dashboard.

## Tests

`node --test test/*.test.mjs` (Node 20+). The tests call the Worker directly,
with a fake GitHub. They also run the issue it writes through
`sunshine/src/sightings.py`, so the Worker and the pipeline cannot drift apart.
