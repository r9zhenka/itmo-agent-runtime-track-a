# First checkpoint-2 model

Verified on **2026-11-19**. The first pair is the repository's custom harness with
`deepseek-ai/DeepSeek-V4.1-Flash-1017`, served through the course's OpenAI-compatible
endpoint `https://litellm-backend.deeppavlov.ai/v1`. Credentials stay in the server's
ignored `.env`; the model receives no provider key.

The course's `projects/README.md`, section 0-1, explicitly permits DeepSeek 4.1 /
4.0 Flash. The version suffix corresponds to the
[official October 17 release](https://api-docs.deepseek.com/news/news261017/).
The provider's model listing and a successful live tool-using request confirmed
the configured model identifier. This identifies the served model, not an
independent verification of the provider's underlying weights.

[Artificial Analysis](https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017)
reports Intelligence Index **33** for its **Max** variant, using index **v5.0.1**.
Its [release overview](https://artificialanalysis.ai/models/releases) shows a
**19–33** range across three effort levels. These figures must not be mixed with
older index versions. Our campaign leaves reasoning effort at the course
provider's default; we have not established that this is the AA Max setting, so
33 is a reference value for that evaluated variant, not a claimed score for our
endpoint configuration.

The campaign fixes `max_tokens=2048`, 16 agent steps, a 90-second provider timeout,
a 600-second run deadline, three concurrent sessions and three repetitions per
task. Provider defaults otherwise remain unchanged. Source hashes and parameters
are saved before the run in `results/cp2-manifest.json`.

One pair establishes a checkpoint-2 baseline. It does not justify a comparative
winner: additional eligible pairs, a fixed environment and the basis/composite
analysis remain checkpoint-3 work.


## Checkpoint 3 verification — 2026-12-01

The course API `/models` exposed exactly one model to the configured key:
`deepseek-ai/DeepSeek-V4.1-Flash-1017`; see the
[public model-list observation](evidence/cp3/provider-models.json). The course's
explicit permission for DeepSeek 4.1/4.0 Flash is the eligibility basis. The
experiment compares three implemented harness policies on this single model,
not different model families. No credentials or provider response bodies are
published.

On 2026-12-01 [Artificial Analysis](https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017)
reported **32 for Max**, Intelligence Index **v5.0.2**. Its
[release overview](https://artificialanalysis.ai/models/releases) showed **19–32**
across three effort levels. The historical 33/v5.0.1 above remains the dated CP2
observation; it is not a current claim. The course endpoint's default effort is
not established as AA Max: 32 is a reference score for the named evaluated
variant, not an independently measured score of our configuration.

The CP3 protocol fixes model ID and `max_tokens=2048`, all other generation
settings at the documented provider defaults, **16 model calls total** per run
including planning/verification, a 600-second run deadline, 30 seconds per tool,
and three parallel sessions. Pilots are separate from 39×3 scored runs per pair.
The exact settings, code and image hashes are frozen in campaign manifests before
scored calls. A provider response does not independently attest underlying weights.
