# Cloudflare hosting

Chimera is local-first. The only thing worth hosting is a **read-only static snapshot** of the dashboard
(`pnpm build:static` writes `web/out`). Ideas editing, "Spark a collision" and the MCP server need the local API,
so they stay on your machine.

Cloudflare now serves static sites from Workers (static assets), not Pages, so this uses `wrangler deploy`.

1. `npx wrangler login` once (you sign in in the browser).
2. Copy `wrangler.example.jsonc` to `wrangler.jsonc` (git-ignored, so your hostname stays private) and edit the hostname.
   `.\deploy\cloudflare\deploy.ps1` then builds the snapshot and deploys. `wrangler.jsonc` declares your hostname as a Custom Domain (edit `chimera.example.com` first),
   so Cloudflare creates the DNS record and certificate itself (the parent domain must be a zone on your Cloudflare account). No manual DNS needed.
3. **Protect it**: Zero Trust -> Access -> Applications -> add your hostname with an "emails: you" policy.
   Without this the snapshot is public. `workers.dev` and preview URLs are switched off in the config.

## Size limits

The snapshot is built to stay on Cloudflare's free plan (20,000 files, 25 MiB each; static asset requests are free).
Nothing runs a Worker script, so visits cannot be billed. Paper pages and search are read from a capped number of
gzipped shard files (`src/chimera/snapshot.py`), so adding papers makes shards bigger, not more numerous.
List pages show at most 2,500 papers per profile and each search word keeps its 100 best papers.
`chimera check-site web/out` runs before every upload and stops one that would not fit.
Each profile adds about 400 app files (more as digests pile up); up to a dozen profiles fit.

arXiv attribution is in the dashboard footer.
