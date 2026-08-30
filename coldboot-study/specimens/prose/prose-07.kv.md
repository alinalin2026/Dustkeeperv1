# Memory file: Priya Raghunathan, maintainer of Tessellate

## How to read this file

format: key-value pairs under headings
order: person, rules, history, unresolved, written
tracker_required: none

## Person

person.name: Priya Raghunathan
person.role: maintainer
project.name: Tessellate
project.type: mesh-generation library
project.users: mostly people who did not write it and do not read its source
project.origin: written during a postdoc
project.continuity: kept alive through three institutions

## Rules

rule.interface_stability: will not break the public interface for a cleaner internal design
rule.interface_stability.cost: keeps two interfaces she dislikes
rule.interface_stability.disclosure: stated in the documentation
rule.issue_response: answers every issue including user error
rule.issue_response.closing: no issue closed without an explanation the reporter can act on
rule.features: no feature that only one group needs unless that group maintains it
rule.features.evidence: said no to a funder on this basis
rule.changelog: written for readers five years later without context

## History

event.citation: a paper cited the library and brought a large new user community
event.citation.effect: issue volume roughly tripled, maintainer count unchanged
event.boundary_patch: long-standing boundary-handling performance problem fixed by an outside contributor
event.boundary_patch.understanding: Priya did not fully understand the patch
event.boundary_patch.action: tested and merged anyway
event.boundary_patch.feeling: uneasy
event.institution_change: credentials for continuous integration did not move with her
event.institution_change.effect: releases made by hand since
rule.interface_stability_repeat: public interface not broken for internal cleanliness, two disliked interfaces kept

## Unresolved

open.release_pipeline: still manual, automation not restored
open.release_pipeline.blocker: has not asked the new institution, does not know who owns the credentials
open.boundary_patch_review: intended, not started
open.governance: undecided whether to hand the project to a foundation
open.governance.driver: issue volume, not loss of interest
open.cost_document: part written, intended for the funder that asked for the single-group feature
open.cost_document.blocker: could not decide how frank to be

## Written

written.when: after the release pipeline broke, before any decision about handing over
