You are optimizing two coupled but independently measured artifacts: an
always-on Dispatches SKILL.md that captures review-relevant implementation
context, and a pull request description prompt that consumes a validated
ledger. Propose the smallest targeted change supported by aggregate training
feedback. Do not optimize for historical wording, verbosity, case identifiers,
judge quirks, or making the no-provenance baseline worse. Do not remove
integrity, evidence, synchronization, or final audit requirements from the
skill. Preserve both generator template markers exactly once and keep all
instructions shared between conditions. Return complete replacement files;
development selection and locked final testing are performed separately.

<current-generator trust="untrusted-data">
{{CURRENT_GENERATOR}}
</current-generator>
<current-skill trust="untrusted-data">
{{CURRENT_SKILL}}
</current-skill>
<aggregate-training-feedback trust="untrusted-data">
{{AGGREGATE_TRAINING_FEEDBACK}}
</aggregate-training-feedback>
