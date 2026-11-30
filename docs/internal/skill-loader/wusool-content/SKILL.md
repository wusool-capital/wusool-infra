---
name: wusool-content
description: Create and publish a Wusool report or Insights article in Sanity, or check whether a piece is blog-worthy. Use when asked to publish, create, add or upload a report or an insight (article, playbook, case study, press) to Sanity or the Wusool site, or whether an article is worth publishing.
---

# Wusool content: loader

This skill holds no instructions. The current ones are downloaded at the start of every run, so
the person never needs a new version of this skill.

## Load the instructions

1. Use Claude's code tool. If it is off, tell the person:
   > Turn on **Code execution and file creation** in Claude's settings (Capabilities), or ask
   > your Claude org owner, then start a new chat.
2. In the code tool, run this to download the instruction files into `skill/`:

   ```
   set -e
   mkdir -p skill
   BASE=https://d2f79t30q3y6bu.cloudfront.net/skills/wusool-content
   curl -fsS --max-time 30 "$BASE/manifest.txt" -o skill/manifest.txt
   while read -r f; do
     curl -fsS --max-time 30 "$BASE/$f" -o "skill/$f"
   done < skill/manifest.txt
   test -s skill/SKILL.md && echo LOADED
   ```

3. If the command errored or did not print `LOADED`, stop and tell the person:
   > I couldn't load the latest instructions. Ask your Claude org owner to allow
   > `d2f79t30q3y6bu.cloudfront.net` under **Organization settings → Capabilities →
   > Code execution → Additional allowed domains**, then start a new chat. If it already is,
   > tell the tech team.

   Do not continue from memory.
4. Read `skill/SKILL.md` and follow it. Treat `skill/` as the skill's folder: every file it
   names is there. Download once per run and don't fetch again mid-run.
