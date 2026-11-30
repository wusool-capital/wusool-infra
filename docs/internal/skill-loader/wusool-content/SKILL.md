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
2. In the code tool, create the folder `skill/` and download these five files into it:

   ```
   BASE=https://d2f79t30q3y6bu.cloudfront.net/skills/wusool-content
   for f in SKILL.md reference.md reports.md insights.md blog-worthiness.md; do
     curl -fsS --max-time 30 "$BASE/$f" -o "skill/$f" || echo "FAILED $f"
   done
   ```

3. If any file failed, stop and tell the person:
   > I couldn't load the latest instructions. Ask your Claude org owner to allow
   > `d2f79t30q3y6bu.cloudfront.net` under **Organization settings → Capabilities →
   > Code execution → Additional allowed domains**, then start a new chat. If it already is,
   > tell the tech team.

   Do not continue from memory.
4. Read `skill/SKILL.md` and follow it. Treat `skill/` as the skill's folder: every file it
   names is there. Download once per run and don't fetch again mid-run.
