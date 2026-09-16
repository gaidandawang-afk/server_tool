# Historical FT runtime compatibility gate

Applicable source branches: codex/debug/ft-tbo-kv-before and
codex/debug/ft-tbo-kv-after, pointing to historical 4af278dd0 and 54ee9906ea.
One bounded run imports historical server_args and Scheduler and saves launch
help before any model/service launch. It validates selected dependency paths via
the standard runtime preparer. No scheduler process or model inference is run.
Pass requires actual imports, launch help and clean source. Outputs include
package provenance, launch-help.txt, imports.txt, assertions and runner status.
This is a compatibility check, not a behavioral or accuracy test.
