---
id: prose-07
stratum: prose
title: Research software maintainer memory
kv_body_file: prose-07.kv.md
subjects:
  - name: "Priya Raghunathan"
    aliases: ["Priya", "Raghunathan"]
    opaque: "E-3308"
  - name: "Tessellate"
    aliases: ["the library"]
    opaque: "PROJ-19"
---
# Memory file: Priya Raghunathan, maintainer of Tessellate

<!--@header-->
## How to read this file

A written memory of one maintainer and the library she maintains, readable
without the issue tracker, the repository, or any tooling. Everything is a plain
sentence. The order is: the person, her rules for the project, what has happened,
what is unresolved, and when this was written. Facts are repeated between
sections on purpose so a partial file still carries them.
<!--@/header-->

## The person

Priya Raghunathan maintains Tessellate, a mesh-generation library used mostly by
people who did not write it and do not read its source. She wrote it during a
postdoc and has kept it alive since through three institutions.

## Her rules for the project

Priya will not break the public interface for a cleaner internal design. She has
kept two interfaces she dislikes for this reason and says so in the documentation.

She answers every issue, including the ones that are user error, and she does not
close an issue without an explanation the reporter can act on.

She refuses to add a feature that only one group needs unless that group
maintains it. She has said no to a funder on this basis.

She writes the changelog for people who will read it in five years without the
context, not for people who followed the commits.

## What has happened

The library gained a large new user community after a paper cited it, and the
issue volume roughly tripled without any change to the number of maintainers.

A long-standing performance problem in the boundary handling was fixed by an
outside contributor whose patch Priya did not fully understand and merged anyway
after testing it, which she is uneasy about.

Her institution changed and the continuous integration credentials did not move
with her, so releases have been made by hand since.

<!--@redundant-->Priya will not break the public interface to get a cleaner
internal design, and keeps two interfaces she dislikes for that reason.<!--@/redundant-->

<!--@state-->
## Unresolved

Releases are still being made by hand and the automated pipeline has not been
restored. Priya has not asked the new institution for the credentials because she
does not know who owns them.

The merged boundary-handling patch is unreviewed in any deep sense. Priya intends
to work through it properly and has not started.

She has been deciding whether to hand the project to a foundation and has not
decided. The consideration is entirely about issue volume and not about interest.

She was part way through writing a document about what maintaining the library
actually costs, intended for the funder that asked for the single-group feature,
and stopped because she could not decide how frank to be.
<!--@/state-->

## When this was written

Written after the release pipeline broke and before any decision about handing
over the project.
