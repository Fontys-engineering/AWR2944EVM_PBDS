Better settle in.

## Architecture Docs

| #   | File                                                           | Content                                                      |
| --- | -------------------------------------------------------------- | ------------------------------------------------------------ |
| 01  | [01_system_context.md](01_system_context.md)                   | What we measure, physics, hardware limits, open requirements |
| 02  | [02_existing_codebase.md](02_existing_codebase.md)             | Current/initial codebase contents                            |
| 03  | [03_existing_runtime.md](03_existing_runtime.md)               | Initial startup and runtime tasks                            |
| 04  | [04_processing_capabilities.md](04_processing_capabilities.md) | What functions we got and what is hw accelerated.            |
| 05  | [05_measurement_algorithms.md](05_measurement_algorithms.md)   | Existing algos                                               |
| 06  | [06_target_architecture.md](06_target_architecture.md)         | firmware architecture that we're going towards               |
| 07  | [07_data_handoff.md](07_data_handoff.md)                       | RF to Ethernet data handoff structure                        |
| 08  | [08_init_and_config.md](08_init_and_config.md)                 | Initialisation flow of target architecture                   |
| 09  | [09_todo_and_feats.md](09_todo_and_feats.md)                   | Todo's for issue tracking (may be moved to github issues)    |
| 10  | [10_data_capture.md](10_data_capture.md)                       | Raw ADC capture with DCA1000EVM over LVDS                    |
| 11  | [11_ethernet_stream.md](11_ethernet_stream.md)                   | Current TCP stream modes, CLI commands, and fixes            |
| 12  | [12_ethernet_drop_statistics.md](12_ethernet_drop_statistics.md) | Ethernet sender drop policy, `enetStats`, raw ADC mode 2     |
| 13  | [13_plasma_poc.md](13_plasma_poc.md)                           | Plasma proof of concept on the MSS: commands, demo, limits   |
| -   | [cfg_comparison/](cfg_comparison/config_2_vs_10.md)            | Capture cfg comparisons (config 2 vs 10) + [calculations](cfg_comparison/calculations.md) |
