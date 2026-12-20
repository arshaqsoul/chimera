# What I want Chimera to watch for

Copy this file to `interests.md` (`chimera init` does it for you) and make it yours. Every bullet becomes an "interest" the triage
step matches papers against; bullets under a heading containing "Not interested", "Avoid", "Exclude" or "Ignore" push papers DOWN.
After editing, run `chimera init` to reload and `chimera triage --redo` to re-score unread papers.

## Goal
- Genuinely new, system-changing AI research I can build on, not incremental benchmark gains.

## Local and efficient AI
- Running capable language models locally on a phone, laptop or home PC instead of in a datacenter
- Quantization, low-bit weights, KV cache compression, speculative decoding, distillation, small models that punch above their size

## Beyond the transformer
- Architectures that could replace or fundamentally change the transformer: state-space models, linear attention, recurrent and memory architectures, test-time learning

## Agents, harnesses and evals
- Agentic workflows, agent memory and skills, tool use and MCP, multi-agent systems, reliable long-horizon agents
- Agent harness design and evaluation methodology: evals, test suites, LLM-as-judge validity, measuring real behaviour

## Problem-finding and solution papers
- Papers that show a real need with evidence (a measurement, failure analysis or user study) and then build the fix
- Studies that expose a bottleneck in how AI systems are built or used, even without a solution yet

## Standards, practices and agentic strategy
- Standards, guidelines, design patterns and process improvement for using AI and agents well; common misuse and how to prevent it

## Cross-domain wildcards
- Mechanisms from neuroscience, biology, physics or information theory that could be transplanted into AI systems

## Not interested (deprioritise these)
- Image, video and 3D generation; speech and music models
- New benchmarks, datasets and surveys that propose no method or finding
