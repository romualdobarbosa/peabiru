# Publish a static replay on Cloudflare Pages, with data from a GitHub Release

The public site is a static replay of one collection run, not a live map: keeping collection running would cost money with no gain for the portfolio. A gold model, `replay_trips`, holds simplified trajectories and is exported to compact files, one per hour, each under the Cloudflare Pages 25 MB limit, with a 100 MB target in total. The files are attached to a dated GitHub Release, and the deploy workflow downloads them and publishes them with the site.

## Considered Options

- Committing the files to the repository was rejected because each new collection would add about 100 MB of binary history.
- Serving from Cloud Storage was rejected because it keeps the site dependent on a paid GCP account after the trial.

## Consequences

- The site never queries BigQuery. Once a release is published, the GCP project can be shut down and the replay stays online.
- If the data does not fit, temporal resolution is reduced until it does, and the README states the resolution used.
