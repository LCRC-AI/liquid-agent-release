<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Liquid Agent Capability Atlas

A gallery of the main interactions: start a conversation, inspect local data, review a plan, run an authorized task and work with the evidence it produces. The primary interactions and entered requests use English; focused language checks also show the optional Chinese interface. This documentation page supports the Docs language switch. Click a screenshot to inspect its full image.

**Prepared for the 3 October 2026 major upgrade.** Current-interface captures: **3–4 October 2026, Europe/Paris**.

[Download the bilingual PDF — complete English edition, then complete Chinese edition](../assets/capability-atlas-2026-10-03/liquid-agent-capability-atlas-2026-10-03.pdf)

Actual application interaction captures from an isolated local workspace. Newly executed scientific examples use explicitly synthetic inputs; no mocked product responses. Individual captions distinguish drafts, plans, active turns and completed results. These captures do not claim that every algorithm, model, device or clinical assay was retested. Real history, including earlier unsuccessful attempts, is retained; a completed-result caption refers to the displayed completed output.


## 01. Your research workspace

[![Your research workspace](../assets/capability-atlas-2026-10-03/01-workbench.jpg)](../assets/capability-atlas-2026-10-03/01-workbench.jpg)

The English workbench keeps conversations, attached sources and skills on the left, dialogue in the centre, and Results and Plan on the right. Compact language, appearance and model controls remain within the existing layout.

Fresh application view; no dataset or scientific analysis is represented by this screen.


## 02. Start now or attach data later

[![Start now or attach data later](../assets/capability-atlas-2026-10-03/02-new-chat.jpg)](../assets/capability-atlas-2026-10-03/02-new-chat.jpg)

New chat offers an explicit choice to attach a dataset folder or begin without data. A conversation can start before an analysis source is available.

Opening the dialog creates no scientific result and grants no analysis permission.


## 03. Inspect the source and review metadata

[![Inspect the source and review metadata](../assets/capability-atlas-2026-10-03/03-sources-metadata.jpg)](../assets/capability-atlas-2026-10-03/03-sources-metadata.jpg)

Attaching the synthetic RNA source reports its scanned files and candidate label column. Metadata → Change prepares a metadata-selection command in the composer for the user to inspect before sending.

The visible command is still a draft. Recognized labels and complete coverage do not establish independent biological replicates or authorize a contrast.


## 04. Stay in control while the agent works

[![Stay in control while the agent works](../assets/capability-atlas-2026-10-03/04-active-turn.jpg)](../assets/capability-atlas-2026-10-03/04-active-turn.jpg)

An actual ddPCR request is active: the conversation shows Working, the task row shows activity, and the composer offers guidance together with Stop current operation.

This captures an active controller connection and its controls; it is not a completed clustering result or proof that cancellation has already occurred.


## 05. Review a focused plan before execution

[![Review a focused plan before execution](../assets/capability-atlas-2026-10-03/05-qc-plan.jpg)](../assets/capability-atlas-2026-10-03/05-qc-plan.jpg)

The agent publishes one descriptive RNA quantification/QC step for the declared synthetic 12-feature, 8-sample matrix. Run next step makes the proposed action explicit.

This is the plan-only state: no analysis has run at this point. No differential expression or clinical interpretation is included.


## 06. Read the guidance behind the work

[![Read the guidance behind the work](../assets/capability-atlas-2026-10-03/06-skills.jpg)](../assets/capability-atlas-2026-10-03/06-skills.jpg)

The maintained skill library opens Analysis Strategy as readable guidance within the workbench, keeping the current conversation and scientific evidence available alongside it.

A guidance package is not an installed engine, a completed analysis or permission to execute. Loading guidance preserves each method’s input and resource requirements.


## 07. From an authorized run to registered results

[![From an authorized run to registered results](../assets/capability-atlas-2026-10-03/07-rna-results.jpg)](../assets/capability-atlas-2026-10-03/07-rna-results.jpg)

The requested QC task has really completed. Results displays the synthetic RNA report and sample-QC table for 12 features across 8 samples, with local registered outputs and a focused next-step explanation.

This is descriptive QC on invented, non-independent practice data. It does not establish case/control discrimination, independent replication or clinical validity.


## 08. Read reports, tables and figures together

[![Read reports, tables and figures together](../assets/capability-atlas-2026-10-03/08-result-figures.jpg)](../assets/capability-atlas-2026-10-03/08-result-figures.jpg)

The registered QC report brings numeric tables and its exploratory PCA figure into the Results panel. Figure controls support zoom and fitting while the original conversation stays visible.

The displayed figure is an actual output from this QC run. Its geometry alone does not explain biological causes or identify patients.


## 09. Ask about a selected figure region

[![Ask about a selected figure region](../assets/capability-atlas-2026-10-03/09-figure-region.jpg)](../assets/capability-atlas-2026-10-03/09-figure-region.jpg)

Dragging a rectangle opens a focused region-question popover. This figure explicitly reports Image only · no mapped data marks, so the selected pixels can be discussed without inventing sample identities.

The screenshot shows a draft region question, not a submitted answer. Exact sample or feature readback requires supported registered mapping evidence.


## 10. Choose the intended local source

[![Choose the intended local source](../assets/capability-atlas-2026-10-03/10-folder-picker.jpg)](../assets/capability-atlas-2026-10-03/10-folder-picker.jpg)

The actual folder picker provides available locations, folder navigation and a path field. Users choose the source they intend to attach rather than silently scanning unrelated folders.

This is a folder-selection state, not a file upload or a scientific execution. Attaching a folder and reviewing one uploaded file are separate interactions.


## 11. Attach one file to a focused message

[![Attach one file to a focused message](../assets/capability-atlas-2026-10-03/11-upload.jpg)](../assets/capability-atlas-2026-10-03/11-upload.jpg)

The file chooser has staged counts_metadata.csv on the composer, alongside a request to inspect only that synthetic metadata file. The attachment is visible before the user sends the message.

This is a staged upload/request, not a completed attachment review. Uploading a single file does not attach its parent folder or authorize analysis.


## 12. Review a single uploaded file

[![Review a single uploaded file](../assets/capability-atlas-2026-10-03/12-attachment-review.jpg)](../assets/capability-atlas-2026-10-03/12-attachment-review.jpg)

A completed answer reviews the explicitly uploaded metadata: 8 rows, 7 columns, 8 samples and 8 declared patients, with no timepoint field. The original QC report remains open.

This file review neither registered a new source nor started analysis. Counts of declared identities do not verify biological pairing.


## 13. Choose a conversation model

[![Choose a conversation model](../assets/capability-atlas-2026-10-03/13-model-selector.jpg)](../assets/capability-atlas-2026-10-03/13-model-selector.jpg)

The compact model menu shows cloud-model choices and credential readiness, with links to manage keys and local models.

The menu was opened for inspection; this capture does not represent a provider switch or a test of every listed model.


## 14. Inspect the local model library

[![Inspect the local model library](../assets/capability-atlas-2026-10-03/14-local-models.jpg)](../assets/capability-atlas-2026-10-03/14-local-models.jpg)

The local library presents readable model names, installation status and hardware availability in the existing small dialog.

No model was downloaded, installed or selected during this library inspection.


## 15. Keep every declared visit in the report

[![Keep every declared visit in the report](../assets/capability-atlas-2026-10-03/15-longitudinal-report.jpg)](../assets/capability-atlas-2026-10-03/15-longitudinal-report.jpg)

The completed synthetic longitudinal report retains six visits: four observed, one uncollected and one QC-failed, together with assay and detection-threshold changes.

This is a descriptive variant/VAF summary. Unavailable visits remain distinct from measured zero and from clinical MRD status.


## 16. See measurement gaps and comparability breaks

[![See measurement gaps and comparability breaks](../assets/capability-atlas-2026-10-03/16-longitudinal-figure.jpg)](../assets/capability-atlas-2026-10-03/16-longitudinal-figure.jpg)

The actual registered timeline shows VAF values and visit availability, breaking trajectories across missing observations and assay/threshold changes.

Plots preserve the declared time representation; they do not infer recurrence, clearance or a clinical negative result.


## 17. Quantify accepted partition counts

[![Quantify accepted partition counts](../assets/capability-atlas-2026-10-03/17-digital-pcr.jpg)](../assets/capability-atlas-2026-10-03/17-digital-pcr.jpg)

A separate synthetic digital-PCR task returns a finite case, a zero-positive case and a saturated case, with the actual concentration table and uncertainty plot.

These accepted counts illustrate the calculation separately from the raw-droplet task. The finite estimate in the captured report does not establish an assay limit of quantification. A zero-positive well retains an upper confidence bound, and a saturated well has no finite concentration estimate.


## 18. Inspect raw-droplet diagnostic suggestions

[![Inspect raw-droplet diagnostic suggestions](../assets/capability-atlas-2026-10-03/18-droplet-diagnostics.jpg)](../assets/capability-atlas-2026-10-03/18-droplet-diagnostics.jpg)

The two-channel ddPCR task has completed on the declared synthetic geometry. Results contains the amplitude plot, event suggestions and QC; all 92 events remain unresolved.

This exercises diagnostic output under unresolved calibration. It is not a successful target classification or a source of accepted counts.


## 19. Open the human droplet review

[![Open the human droplet review](../assets/capability-atlas-2026-10-03/19-droplet-review.jpg)](../assets/capability-atlas-2026-10-03/19-droplet-review.jpg)

Review droplets opens the actual amplitude plot and paginated event table, with reviewer/evidence fields and explicit controls for accepted or excluded events.

This initial review contains no accepted decisions; the unresolved automatic labels cannot be accepted as target evidence.


## 20. Make an individual event decision

[![Make an individual event decision](../assets/capability-atlas-2026-10-03/20-manual-droplet.jpg)](../assets/capability-atlas-2026-10-03/20-manual-droplet.jpg)

The operator edits one event, choosing manual acceptance, explicit target labels and a reason tied to the synthetic generator. Draft decisions stay visible across pages.

This is an unsaved review draft; a selected label is not an automatic classification or expert assay calibration.


## 21. Confirm evidence before publishing counts

[![Confirm evidence before publishing counts](../assets/capability-atlas-2026-10-03/21-review-confirmation.jpg)](../assets/capability-atlas-2026-10-03/21-review-confirmation.jpg)

Four explicit synthetic event decisions, reviewer details and label evidence are present. The operator checks the confirmation before Save review and quantify.

The screen is the confirmation draft before saving. The remaining events are excluded by the declared policy rather than silently accepted.


## 22. Save a reviewed, immutable result

[![Save a reviewed, immutable result](../assets/capability-atlas-2026-10-03/22-reviewed-quantification.jpg)](../assets/capability-atlas-2026-10-03/22-reviewed-quantification.jpg)

Review 1 saved confirms a real publication to Results. FAM and HEX each have 2 positive partitions among 4 accepted partitions; earlier records remain unchanged.

Only four manually reviewed synthetic events entered the denominator; 88 were excluded. Conditional Poisson arithmetic is not full-well truth or clinical validation.


## 23. Inspect a cfDNA length fit

[![Inspect a cfDNA length fit](../assets/capability-atlas-2026-10-03/23-size-fit.jpg)](../assets/capability-atlas-2026-10-03/23-size-fit.jpg)

The configured ordinary fit really completed on a synthetic 201-bin histogram. Results shows the observed curve, two-component fit and residuals; the declared centers and bounds were retained.

Component weights are mathematical fit weights, not calibrated tumour fractions. Earlier unsuccessful messages remain in history; only completed outputs are displayed.


## 24. Evaluate a frozen prediction study

[![Evaluate a frozen prediction study](../assets/capability-atlas-2026-10-03/24-frozen-prediction.jpg)](../assets/capability-atlas-2026-10-03/24-frozen-prediction.jpg)

The actual logistic study uses 30 training and 12 validation samples, selecting at most 3 of 6 features using training data. Validation AUROC is 0.917; the chosen threshold has sensitivity 0 and specificity 1.

These are synthetic sample-level results. Supplied group IDs were checked, but independent patient identity and patient-disjointness were not established.


## 25. Feature-level plasma proteomics

[![Feature-level plasma proteomics](../assets/capability-atlas-2026-10-03/25-proteomics.jpg)](../assets/capability-atlas-2026-10-03/25-proteomics.jpg)

The supported independent-design branch ran on four invented biological subjects and two proteins, keeping normalization none, complete_only and the B-A contrast. Registered estimates, uncertainty and QC tables can be reviewed locally.

This is the implemented research subset. Full original-version MSstats numerical parity and real-assay validation are not established by this example.


## 26. Integrate explicitly paired molecular views

[![Integrate explicitly paired molecular views](../assets/capability-atlas-2026-10-03/26-paired-multiomics.jpg)](../assets/capability-atlas-2026-10-03/26-paired-multiomics.jpg)

The owned DIABLO complete-view task completed with its frozen legacy profile, two components and keepX. The synthetic example contains twelve training pairs and four held-out samples; registered components, loadings and categorical votes remain available.

Four synthetic held-out samples illustrate the recorded complete-view centroid workflow; they do not estimate patient performance.


## 27. Extract LC-MS features and inspect QC

[![Extract LC-MS features and inspect QC](../assets/capability-atlas-2026-10-03/27-lcms-qc.jpg)](../assets/capability-atlas-2026-10-03/27-lcms-qc.jpg)

Actual extraction processes four synthetic centroid-MS1 runs with 72 scans each, producing 12 unidentified features, TIC plots and diagnostic QC from two pooled-QC injections and a blank.

This run applies no blank filtering or drift correction and identifies no compounds; diagnostic QC is a separate declared policy.


## 28. Keep a reusable professional note

[![Keep a reusable professional note](../assets/capability-atlas-2026-10-03/28-method-memory.jpg)](../assets/capability-atlas-2026-10-03/28-method-memory.jpg)

The Method rule action saved a note about preserving missing visits and QC failures. Opening Professional Practice Notes displays the saved text alongside the retained report.

A personal note records guidance for future work; it neither installs a tool nor changes the maintained scientific method implementation.


## 29. Combine context from separate conversations

[![Combine context from separate conversations](../assets/capability-atlas-2026-10-03/29-linked-tasks.jpg)](../assets/capability-atlas-2026-10-03/29-linked-tasks.jpg)

The joint conversation contains real handoffs from RNA QC and the longitudinal task, with separate summaries and an integrated explanation for follow-up questions.

No analysis was run or datasets merged by linking. The summaries explicitly do not establish matched samples or overlapping cohorts.


## 30. Stop the current conversational operation

[![Stop the current conversational operation](../assets/capability-atlas-2026-10-03/30-stop-request.jpg)](../assets/capability-atlas-2026-10-03/30-stop-request.jpg)

Clicking Stop on the active no-analysis request produces Stop requested, with the response halted and existing outputs retained.

This is the actual conversation cancellation path; it does not demonstrate termination of every possible external scientific worker.


## 31. Restore a conversation from Trash

[![Restore a conversation from Trash](../assets/capability-atlas-2026-10-03/31-conversation-trash.jpg)](../assets/capability-atlas-2026-10-03/31-conversation-trash.jpg)

The isolated cancellation-test conversation is in Trash, exposing the small Restore and Delete permanently controls while the linked conversation remains readable.

Restore was clicked and checked after this capture. No permanent deletion was used in this round trip.


## 32. Change the interface without rewriting evidence

[![Change the interface without rewriting evidence](../assets/capability-atlas-2026-10-03/32-interface-language.jpg)](../assets/capability-atlas-2026-10-03/32-interface-language.jpg)

The optional Simplified Chinese interface translates controls while the existing English conversation and scientific report remain in their original language.

This is a focused locale check. Interface locale does not prescribe the model’s reply language or translate historical research results.


## 33. Return to the public-facing portal

[![Return to the public-facing portal](../assets/capability-atlas-2026-10-03/33-portal-home.jpg)](../assets/capability-atlas-2026-10-03/33-portal-home.jpg)

The current English portal presents its liquid-biopsy mission over a full-screen water background, with compact Explore, Our story and Docs navigation.

This image is a dated frame of the animated portal; current entry controls and usage terms remain available from the portal.


## 34. Explore the workspace and reach the Docs

[![Explore the workspace and reach the Docs](../assets/capability-atlas-2026-10-03/34-portal-explore.jpg)](../assets/capability-atlas-2026-10-03/34-portal-explore.jpg)

Explore keeps Start with data. Get to analysis. beside a Read the Docs link and the existing animated workspace demonstration.

The embedded demonstration is retained portal media, not a newly executed patient-cohort analysis for this Atlas.


## 35. Read the scientific mission

[![Read the scientific mission](../assets/capability-atlas-2026-10-03/35-portal-story.jpg)](../assets/capability-atlas-2026-10-03/35-portal-story.jpg)

Our story connects Leicester’s DNA research tradition with liquid-biopsy investigation and the mission Intelligence in service of life.

This is the existing mission page, not an algorithm result or a claim of clinical deployment.


## 36. Move from the portal to detailed guidance

[![Move from the portal to detailed guidance](../assets/capability-atlas-2026-10-03/36-docs-methods.jpg)](../assets/capability-atlas-2026-10-03/36-docs-methods.jpg)

The English Docs methods page presents supported inputs, implementation scope and links to exact contracts and validation, with the site navigation still available.

Documentation explains readiness and scope; reading a page starts no scientific job.


## 37. Switch Docs language on the same page

[![Switch Docs language on the same page](../assets/capability-atlas-2026-10-03/37-docs-chinese.jpg)](../assets/capability-atlas-2026-10-03/37-docs-chinese.jpg)

The Docs language control opens the Chinese version of the same advanced-methods route, translating the article and navigation.

The portal stays English-only. This optional Docs translation does not rewrite prior workbench conversations or reports.


## 38. Learn from a traceable reference

[![Learn from a traceable reference](../assets/capability-atlas-2026-10-03/38-reference-learning.jpg)](../assets/capability-atlas-2026-10-03/38-reference-learning.jpg)

Learn distilled a non-sensitive, invented workflow note into Liquid-biopsy source notes. The readable note preserves its source and can inform later reasoning while the existing RNA report stays available.

Reference learning adds guidance, not a scientific execution engine or evidence of clinical validity. The two added notes belong only to the disposable acceptance workspace.

## A map of the research capabilities

These method families use the same workbench interactions. They summarize implemented, supported research subsets; the screenshots above are an interaction gallery rather than a claim that every method was executed again for this edition.

| Family | Supported research scope |
| --- | --- |
| cfDNA signals | QC and registered plots for supported fragments, lengths, variants/VAF, copy-number and methylation/signal matrices; each job checks actual input roles, units and references. |
| cfRNA and sequence evidence | Count QC and declared independent-group contrasts; scoped peaks, frozen counts, target read/pair evidence and conditional original-resource representations. |
| Digital PCR, cells and vesicles | Accepted-partition quantification with counting intervals; raw-droplet suggestions require human review. Supported CTC count/volume and processed extracellular-vesicle summaries. |
| Proteins and metabolites | Centroid mzML feature extraction/QC, supported feature-level proteomics designs, and processed protein/metabolite matrices. Features do not imply molecular identification. |
| Paired multiomics | Single-group Gaussian MOFA discovery with optional frozen held-out factors, and complete-view DIABLO centroid majority or training-weighted votes under explicit pairing and validation contracts; votes retain their research meaning. |
| Longitudinal research | Registered trajectories preserve measured zero, unavailable visits and comparability breaks. Patient-matched CNA and length-model research retain their distinct resource and scope gates. |
| Predictive research | Explicit training/validation separation, training-only preprocessing and selection, frozen evaluation and comparison of completed studies. |


The maintained library contains **44 guidance skills**. The advisor has **62 method registrations**, including advisory and external entries; the **14 experimental upgrade routes** span **13 workstreams**. These are catalog counts, not installed-engine or clinically validated-assay counts.

Inputs, assay/design support, dependencies and independently reviewed resources still determine readiness. A readable diagnostic or a loaded skill is not an executable task. Research outputs do not automatically become diagnoses, calibrated clinical tumour fractions or MRD status.

Continue with the [workbench guide](web-ui.md), [real cfRNA walkthrough](workspace-walkthrough.md), [advanced methods](../guides/upgraded-methods.md), [exact method contracts](../reference/upgrade-method-contracts.md) and [validation boundaries](../reference/research-validation.md). The [capability matrix](../reference/capability-matrix.md) and [current state](../reference/current-state.md) retain the wider dated evidence.

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>

# Liquid Agent 能力图谱

本图库展示主要交互：开始对话、检查本地数据、审阅计划、执行已授权任务，以及基于产物继续研究。主要交互与输入请求使用英文；聚焦的语言检查也展示可选中文界面。说明文字随 Docs 的英语/中文切换。点击截图可查看完整图像。

**针对 2026 年 10 月 3 日大更新制作。** 当前界面截图取得于 **2026 年 10 月 3–4 日，Europe/Paris**。

[下载双语 PDF — 先完整英文版，再完整中文版](../assets/capability-atlas-2026-10-03/liquid-agent-capability-atlas-2026-10-03.pdf)

在隔离本地工作台取得的真实程序交互截图；新执行的科学示例使用明确声明的合成输入，不伪造产品响应。各图分别标明草稿、计划、活动请求和已完成结果，不声称本轮重新验收每个算法、模型、设备或临床检测。真实历史（包括先前未成功的尝试）仍保留；已完成结果的说明指向画面中展示的正式完成产物。


## 01. 研究工作台

[![研究工作台](../assets/capability-atlas-2026-10-03/01-workbench.jpg)](../assets/capability-atlas-2026-10-03/01-workbench.jpg)

英文工作台左侧集中显示会话、数据源与技能，中间是对话，右侧是 Results 和 Plan。语言、外观与模型的精简控件延续原有布局。

这是新建工作台的实际画面；本图不代表已经载入数据或完成科学分析。


## 02. 立即开始，或稍后添加数据

[![立即开始，或稍后添加数据](../assets/capability-atlas-2026-10-03/02-new-chat.jpg)](../assets/capability-atlas-2026-10-03/02-new-chat.jpg)

New chat 让用户明确选择现在添加数据文件夹，或先开始无数据会话。对话可以先于分析数据的准备。

打开此对话框不会生成科学结果，也不构成分析授权。


## 03. 检查数据源并审阅元数据

[![检查数据源并审阅元数据](../assets/capability-atlas-2026-10-03/03-sources-metadata.jpg)](../assets/capability-atlas-2026-10-03/03-sources-metadata.jpg)

添加合成 RNA 数据源后，系统显示扫描文件与候选标签列。Metadata → Change 将元数据选择命令放入输入框，供用户提交前检查。

画面中的命令仍是草稿。识别出标签且覆盖完整，不等于确认独立生物学重复，也不授权差异对比。


## 04. 任务进行时保持控制

[![任务进行时保持控制](../assets/capability-atlas-2026-10-03/04-active-turn.jpg)](../assets/capability-atlas-2026-10-03/04-active-turn.jpg)

真实 ddPCR 请求正在进行：对话显示 Working，会话行显示活动状态，输入框可追加指导，并提供 Stop current operation 控件。

本图记录控制器连接中的实际状态与操作控件，不代表液滴聚类已经完成，也不代表停止操作已经发生。


## 05. 执行前审阅聚焦的计划

[![执行前审阅聚焦的计划](../assets/capability-atlas-2026-10-03/05-qc-plan.jpg)](../assets/capability-atlas-2026-10-03/05-qc-plan.jpg)

代理针对已声明的合成 12 特征、8 样本矩阵发布一个描述性 RNA 定量/QC 步骤。Run next step 明确展示拟执行的动作。

这是仅规划状态：此时尚未执行分析，计划不包含差异表达或临床解读。


## 06. 阅读分析背后的专业指导

[![阅读分析背后的专业指导](../assets/capability-atlas-2026-10-03/06-skills.jpg)](../assets/capability-atlas-2026-10-03/06-skills.jpg)

工作台中的维护技能库可打开 Analysis Strategy，直接阅读专业指导，同时保留当前会话与科学证据。

指导包不等于已安装引擎、已完成分析或执行授权。读取指导仍需遵守相应方法的输入与资源条件。


## 07. 从明确授权到注册结果

[![从明确授权到注册结果](../assets/capability-atlas-2026-10-03/07-rna-results.jpg)](../assets/capability-atlas-2026-10-03/07-rna-results.jpg)

用户要求的 QC 任务已经真实执行完成。Results 展示 12 特征、8 样本的合成 RNA 报告与样本 QC 表，并保留本地注册产物及聚焦的下一步说明。

这是针对虚构且非独立练习数据的描述性 QC，不建立病例/对照区分能力、独立重复或临床有效性。


## 08. 同时审阅报告、表格与图形

[![同时审阅报告、表格与图形](../assets/capability-atlas-2026-10-03/08-result-figures.jpg)](../assets/capability-atlas-2026-10-03/08-result-figures.jpg)

注册的 QC 报告在 Results 中同时呈现数值表与探索性 PCA 图。图形控件支持缩放和适配显示，原有对话仍可随时参照。

图形是本轮 QC 的真实产物。仅凭图形几何关系，不能解释生物学原因或识别患者。


## 09. 针对图形选区提问

[![针对图形选区提问](../assets/capability-atlas-2026-10-03/09-figure-region.jpg)](../assets/capability-atlas-2026-10-03/09-figure-region.jpg)

拖出矩形后可在弹出框中围绕该区域提问。本图明确显示 Image only · no mapped data marks，因此可以讨论图像，但不能凭空推断样本身份。

本图展示选区问题草稿，尚未提交并取得回答。精确读取样本或特征身份，需要受支持的注册映射证据。


## 10. 选择指定的本地数据源

[![选择指定的本地数据源](../assets/capability-atlas-2026-10-03/10-folder-picker.jpg)](../assets/capability-atlas-2026-10-03/10-folder-picker.jpg)

真实文件夹选择器提供可用位置、逐级浏览和路径输入。用户明确选择准备添加的数据源，系统不会因此静默扫描无关目录。

这是文件夹选择状态，不是单文件上传或科学执行。添加文件夹与审阅一个上传文件属于不同交互。


## 11. 向聚焦的消息添加一个文件

[![向聚焦的消息添加一个文件](../assets/capability-atlas-2026-10-03/11-upload.jpg)](../assets/capability-atlas-2026-10-03/11-upload.jpg)

文件选择操作已将 counts_metadata.csv 添加到输入框，并配有仅检查该合成元数据文件的请求。用户发送消息前即可看到附件。

这是待发送的上传附件与请求，不代表附件审阅已经完成。上传单个文件不会添加其父目录，也不授权分析。


## 12. 审阅单个上传文件

[![审阅单个上传文件](../assets/capability-atlas-2026-10-03/12-attachment-review.jpg)](../assets/capability-atlas-2026-10-03/12-attachment-review.jpg)

已完成的回答审查了明确上传的元数据：8 行、7 列、8 个样本、8 个声明患者，且缺少时间点字段。原 QC 报告仍可查看。

此次文件审查未注册新数据源，也未开始分析；声明身份的计数不能证明生物学配对关系。


## 13. 选择对话模型

[![选择对话模型](../assets/capability-atlas-2026-10-03/13-model-selector.jpg)](../assets/capability-atlas-2026-10-03/13-model-selector.jpg)

精简模型菜单展示云端模型选项与凭据状态，并提供密钥管理及本地模型管理入口。

本图是菜单检查状态，不代表切换了 provider，也不代表已测试所有列出的模型。


## 14. 检查本地模型库

[![检查本地模型库](../assets/capability-atlas-2026-10-03/14-local-models.jpg)](../assets/capability-atlas-2026-10-03/14-local-models.jpg)

本地模型库以现有的小型对话框显示易读模型名、安装状态与硬件可用性。

此次模型库检查未下载、安装或选用任何模型。


## 15. 报告保留每个声明访视

[![报告保留每个声明访视](../assets/capability-atlas-2026-10-03/15-longitudinal-report.jpg)](../assets/capability-atlas-2026-10-03/15-longitudinal-report.jpg)

已完成的合成纵向报告保留六次访视：四次有测量、一次未采集、一次 QC 失败，并保留检测版本与检出阈值变化。

这是描述性的变异/VAF 摘要；不可用访视与实测零、临床 MRD 状态保持区别。


## 16. 查看测量缺口与可比性断点

[![查看测量缺口与可比性断点](../assets/capability-atlas-2026-10-03/16-longitudinal-figure.jpg)](../assets/capability-atlas-2026-10-03/16-longitudinal-figure.jpg)

真实注册的时间线同时显示 VAF 与访视可用性，在缺测及检测/阈值变化处断开连线。

图形保留已声明的时间表示，不推断复发、清除或临床阴性。


## 17. 量化已接受的分区计数

[![量化已接受的分区计数](../assets/capability-atlas-2026-10-03/17-digital-pcr.jpg)](../assets/capability-atlas-2026-10-03/17-digital-pcr.jpg)

独立的合成数字 PCR 任务给出了有限浓度估计、零阳性孔及饱和孔三类结果，图中可见当时的浓度表与不确定性图。

这些接受计数来自单独的计算示例，与原始液滴任务相互独立。历史报告中的有限浓度估计不足以确立检测方法的定量限。零阳性孔仍有置信区间上界，饱和孔没有有限浓度估计。


## 18. 检查原始液滴诊断建议

[![检查原始液滴诊断建议](../assets/capability-atlas-2026-10-03/18-droplet-diagnostics.jpg)](../assets/capability-atlas-2026-10-03/18-droplet-diagnostics.jpg)

双通道 ddPCR 任务已在声明的合成几何数据上完成。Results 包含幅度图、事件建议与 QC；92 个事件仍全部未决。

此例演示校准未解决时的诊断输出，不代表成功的靶标分类，也不能直接作为接受计数。


## 19. 打开人工液滴复核

[![打开人工液滴复核](../assets/capability-atlas-2026-10-03/19-droplet-review.jpg)](../assets/capability-atlas-2026-10-03/19-droplet-review.jpg)

Review droplets 打开真实幅度图与分页事件表，并提供复核人、证据及明确接受/排除事件的控件。

初始复核尚无接受决定；未解决的自动标签不能直接作为靶标证据接受。


## 20. 作出单事件决定

[![作出单事件决定](../assets/capability-atlas-2026-10-03/20-manual-droplet.jpg)](../assets/capability-atlas-2026-10-03/20-manual-droplet.jpg)

操作者编辑单个事件，选择人工接受、明确靶标标签，并填写与合成生成器有关的理由。草稿决定在分页浏览时保留。

这是尚未保存的复核草稿；选择标签不等于自动分类或专家检测校准。


## 21. 发布计数前确认复核证据

[![发布计数前确认复核证据](../assets/capability-atlas-2026-10-03/21-review-confirmation.jpg)](../assets/capability-atlas-2026-10-03/21-review-confirmation.jpg)

已填写四个明确的合成事件决定、复核人及标签证据。操作者勾选确认后才能使用 Save review and quantify。

画面是保存前的确认草稿。其余事件按声明策略排除，不会被静默接受。


## 22. 保存复核后的不可变结果

[![保存复核后的不可变结果](../assets/capability-atlas-2026-10-03/22-reviewed-quantification.jpg)](../assets/capability-atlas-2026-10-03/22-reviewed-quantification.jpg)

Review 1 saved 确认产物已真实发布到 Results。FAM 与 HEX 各为四个接受分区中的两个阳性分区；先前记录保持不变。

仅四个人工复核的合成事件进入分母，88 个被排除。条件 Poisson 算术不代表整孔真实值或临床验证。


## 23. 审阅 cfDNA 长度拟合

[![审阅 cfDNA 长度拟合](../assets/capability-atlas-2026-10-03/23-size-fit.jpg)](../assets/capability-atlas-2026-10-03/23-size-fit.jpg)

配置后的普通拟合已在合成的 201 分箱直方图上真实完成。Results 展示观测曲线、双组分拟合和残差，并保留原声明的中心与边界。

组分权重是数学拟合权重，不是经过校准的肿瘤比例。历史中的失败消息仍保留，正式结果展示只使用完成产物。


## 24. 评估冻结的预测研究

[![评估冻结的预测研究](../assets/capability-atlas-2026-10-03/24-frozen-prediction.jpg)](../assets/capability-atlas-2026-10-03/24-frozen-prediction.jpg)

真实逻辑回归研究使用 30 个训练及 12 个验证样本，仅在训练内从六个特征中最多选三个。验证 AUROC 为 0.917，但选定阈值的灵敏度为零、特异度为一。

这是合成数据的样本层结果。检查了提供的组 ID，但未确证独立患者身份及患者隔离。


## 25. 血浆蛋白特征层统计

[![血浆蛋白特征层统计](../assets/capability-atlas-2026-10-03/25-proteomics.jpg)](../assets/capability-atlas-2026-10-03/25-proteomics.jpg)

支持的独立设计分支在四个虚构生物学个体、两个蛋白上完成，保留无归一化、complete_only 和 B-A 对比。用户可在本地审阅注册估计值、不确定性及 QC 表。

这是已实现的研究子集；本示例不建立完整原版 MSstats 数值一致性或真实检测验证。


## 26. 整合明确配对的分子视图

[![整合明确配对的分子视图](../assets/capability-atlas-2026-10-03/26-paired-multiomics.jpg)](../assets/capability-atlas-2026-10-03/26-paired-multiomics.jpg)

会话拥有的 DIABLO 完整视图任务按冻结的 legacy profile、两个组分与 keepX 完成。合成示例包含十二个训练配对和四个留出样本，并保留注册组分、载荷及类别投票。

四个合成留出样本演示当时记录的完整视图质心流程，不能估计患者表现。


## 27. 提取 LC-MS 特征并检查 QC

[![提取 LC-MS 特征并检查 QC](../assets/capability-atlas-2026-10-03/27-lcms-qc.jpg)](../assets/capability-atlas-2026-10-03/27-lcms-qc.jpg)

真实提取处理四个合成 centroid-MS1 运行，每个包含 72 个扫描，生成 12 个未鉴定特征、TIC 图，以及基于两次 pooled-QC 注射与空白的诊断 QC。

本轮未进行空白过滤或漂移校正，也未鉴定化合物；诊断 QC 属于独立声明的策略。


## 28. 保存可复用的专业备注

[![保存可复用的专业备注](../assets/capability-atlas-2026-10-03/28-method-memory.jpg)](../assets/capability-atlas-2026-10-03/28-method-memory.jpg)

Method rule 操作保存了保留缺测访视与 QC 失败的备注。打开 Professional Practice Notes 后，已保存文字与原报告可并排查看。

个人备注记录未来工作的指导，不安装工具，也不修改维护中的科学算法实现。


## 29. 结合独立会话的上下文

[![结合独立会话的上下文](../assets/capability-atlas-2026-10-03/29-linked-tasks.jpg)](../assets/capability-atlas-2026-10-03/29-linked-tasks.jpg)

综合会话包含 RNA QC 与纵向任务的真实交接、独立摘要及综合说明，可继续提出联合问题。

关联本身未运行分析或合并数据集；摘要明确没有确证样本配对或队列重叠。


## 30. 停止当前对话操作

[![停止当前对话操作](../assets/capability-atlas-2026-10-03/30-stop-request.jpg)](../assets/capability-atlas-2026-10-03/30-stop-request.jpg)

对活动中的无分析请求点击 Stop 后，出现 Stop requested，停止回答并保留已有产物。

这是实际的对话取消路径，不代表已演示所有外部科学 worker 的终止。


## 31. 从回收站恢复会话

[![从回收站恢复会话](../assets/capability-atlas-2026-10-03/31-conversation-trash.jpg)](../assets/capability-atlas-2026-10-03/31-conversation-trash.jpg)

隔离的取消测试会话位于 Trash，显示精简的 Restore 与 Delete permanently 控件，同时综合会话仍可阅读。

截图之后实际点击并检查了恢复；本轮移入/恢复没有执行永久删除。


## 32. 切换界面而不改写证据

[![切换界面而不改写证据](../assets/capability-atlas-2026-10-03/32-interface-language.jpg)](../assets/capability-atlas-2026-10-03/32-interface-language.jpg)

可选简体中文界面翻译操作控件，既有英文对话与科学报告仍保留原语言。

这是聚焦的语言检查。界面语言不规定模型回答语言，也不翻译历史科研结果。


## 33. 返回公开门户

[![返回公开门户](../assets/capability-atlas-2026-10-03/33-portal-home.jpg)](../assets/capability-atlas-2026-10-03/33-portal-home.jpg)

当前英文门户以全屏水面背景呈现液体活检使命，并提供精简的 Explore、Our story 与 Docs 导航。

这是动态门户的一帧历史截图；当前入口控件和使用条款可从门户查看。


## 34. 探索工作台并进入 Docs

[![探索工作台并进入 Docs](../assets/capability-atlas-2026-10-03/34-portal-explore.jpg)](../assets/capability-atlas-2026-10-03/34-portal-explore.jpg)

Explore 以 Start with data. Get to analysis. 标语配合 Read the Docs 链接及既有动态工作台演示。

嵌入演示是保留的门户媒体，不是本图谱新执行的患者队列分析。


## 35. 阅读科学使命

[![阅读科学使命](../assets/capability-atlas-2026-10-03/35-portal-story.jpg)](../assets/capability-atlas-2026-10-03/35-portal-story.jpg)

Our story 将莱斯特的 DNA 研究传统与液体活检探索连接起来，表达 Intelligence in service of life 的使命。

这是既有使命页面，不是算法结果或临床部署声明。


## 36. 从门户进入详细指南

[![从门户进入详细指南](../assets/capability-atlas-2026-10-03/36-docs-methods.jpg)](../assets/capability-atlas-2026-10-03/36-docs-methods.jpg)

英文 Docs 方法页面展示支持输入、实现范围及确切契约/验证链接，并保留文档站导航。

文档解释就绪条件与范围；阅读页面不会开始科学任务。


## 37. 在同一文档页切换语言

[![在同一文档页切换语言](../assets/capability-atlas-2026-10-03/37-docs-chinese.jpg)](../assets/capability-atlas-2026-10-03/37-docs-chinese.jpg)

Docs 语言控件打开同一高级方法路径的中文版，同时翻译文章与导航。

门户保持仅英文。可选的 Docs 翻译不改写既有工作台对话或报告。


## 38. 从可追溯参考资料学习

[![从可追溯参考资料学习](../assets/capability-atlas-2026-10-03/38-reference-learning.jpg)](../assets/capability-atlas-2026-10-03/38-reference-learning.jpg)

Learn 将不含敏感信息的虚构流程说明提炼为 Liquid-biopsy source notes。可阅读备注保留来源，能支持后续推理，同时已有 RNA 报告仍可查看。

参考学习增加指导，不会安装科学执行引擎或建立临床有效性。新增的两条备注仅属于可清理的验收工作区。

## 研究能力范围图

这些方法类别沿用同一套工作台交互，下面概括已实现且受支持的研究子集。上方截图展示交互方式，不代表本版重新执行了每一种方法。

| 类别 | 支持的研究范围 |
| --- | --- |
| cfDNA 信号 | 支持的片段、长度、变异/VAF、拷贝数、甲基化/信号矩阵的 QC 与注册图形；每项任务检查实际输入角色、单位和参考。 |
| cfRNA 与序列证据 | 计数 QC 与已声明的独立组差异对比；限定范围的峰、冻结计数、靶序列读段/读对证据，以及条件满足时的原资源表示。 |
| 数字 PCR、细胞与囊泡 | 接受分区的定量与计数区间；原始液滴建议须经人工复核。支持的 CTC 计数/体积及处理后细胞外囊泡摘要。 |
| 蛋白与代谢物 | Centroid mzML 特征提取/QC、支持的特征层蛋白组设计，以及处理后的蛋白/代谢物矩阵。特征不等于分子鉴定。 |
| 配对多组学 | 明确配对及验证契约下的单组 Gaussian MOFA 发现、可选冻结保留集因子，以及完整视图 DIABLO 质心多数或训练加权投票；投票保留研究含义。 |
| 纵向研究 | 登记轨迹保留实测零、不可用访视与可比性断点。同患者 CNA 与长度模型研究保留各自的资源及适用范围条件。 |
| 预测研究 | 明确隔离训练与验证，训练内预处理/选择，冻结评估以及已完成研究的比较。 |


维护库包含 **44 个指导技能**。顾问目录有 **62 个方法条目**（包括指导及外部方法），其中 **14 条实验性升级路径**覆盖 **13 个工作项**。这些是目录数量，不是已安装引擎或已临床验证检测的数量。

是否就绪仍取决于输入、检测/设计范围、依赖，以及经独立审核的资源。可读诊断或已加载技能不等于可执行任务。研究输出不会自动成为诊断、经过临床校准的肿瘤比例或 MRD 状态。

继续阅读[工作台指南](web-ui.md)、[真实 cfRNA 图文流程](workspace-walkthrough.md)、[高级方法](../guides/upgraded-methods.md)、[确切方法契约](../reference/upgrade-method-contracts.md)与[验证边界](../reference/research-validation.md)。[能力矩阵](../reference/capability-matrix.md)和[当前状态](../reference/current-state.md)保留更广泛、日期明确的证据。
