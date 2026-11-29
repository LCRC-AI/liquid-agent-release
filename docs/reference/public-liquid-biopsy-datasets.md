<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Public Liquid-Biopsy Dataset Inventory

These public studies provide examples of inputs compatible with declared Liquid Agent workflows. A study's biological goal describes the source publication, rather than a validated product prediction. Check the actual released file, assay scale, sample identity, reference and usage rights before analysis. Availability and download status can change; links below identify the original study.

## Supplied tables, intervals and tracks

The table records the specific input representation. Processed abundance tables, tracks and raw reads each follow their own [input contracts](upgrade-method-contracts.md).

| Dataset / accession | Modality / assay | Source study goal | Supported input route | Input scope | Original source | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `GSE243474` | Plasma cfDNA epigenomic profiling (`cfChIP`-like / `cfMeDIP`-like interval data) | Cancer subtyping and HER2-related stratification from plasma epigenomic signals | `blood_preprocessing` -> `blood_encoding` (`cfchip_seq` / `cfmedip_seq`) -> standard `cfdna_analysis` / `cfdna_visualization` -> raw-signal suites | Native now | [GEO GSE243474](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE243474) | This is the cohort we have already used most heavily during development. |
| `GSE280708` | Plasma cfDNA epigenomic profiling in translocation renal cell carcinoma | Non-invasive subtype / biology readout from plasma chromatin-style signals | `blood_preprocessing` -> `cfchip_seq`-style encoding -> grouped cfDNA analysis / raw-signal analysis | Native now | [GEO GSE280708](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE280708) | Good candidate for testing another disease area with similar signal geometry. |
| `GSE291318` | Plasma cfDNA epigenomic / chromatin-state profiling in advanced prostate cancer | Detect lineage plasticity / treatment-emergent transformation from plasma | `blood_preprocessing` -> epigenomic blood encoding -> cfDNA analysis / raw-signal review | Native now | [GEO GSE291318](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE291318) | Good stress test for longitudinal and phenotype-labelled plasma epigenomic workflows. |
| `GSE171434` | Plasma cfDNA sequencing for transcription-factor / nucleosome dynamics | Infer tissue-of-origin or regulatory activity from cfDNA fragmentation around TF binding sites | raw-signal suites -> custom region-centric analysis -> optional sequence encoding | Native now for first-pass bigWig raw-signal review | [GEO GSE171434](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE171434) | Locally validated on 12 BED.GZ fragment-center files and 6 bigWig tracks; the responsive first-pass route selects a lightweight representative bigWig and writes numeric summaries, PNG plots, CSV summaries, and a browser-track manifest. |
| `GSE71378` | Plasma cfDNA nucleosome-footprint / fragmentation study | Detect nucleosome and tissue-of-origin footprints in circulating DNA | `blood_preprocessing` -> raw-signal fragmentomics -> track/footprint summaries; lengths only from qualified molecules | Partial now | [GEO GSE71378](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE71378) | Useful as a classic fragmentation benchmark and healthy-control reference. |
| `GSE150468` | Pancreatic cancer plasma cfDNA methylation (`MBD-seq`-style enrichment methylome) | Early detection / classification from cfDNA methylation signals | assay-specific preprocessing -> epigenomic region summaries -> cfDNA analysis | Partial now | [GEO GSE150468](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE150468) | Best handled as methylation-enrichment data rather than generic interval files. |
| `GSE214344` | Breast cancer plasma cfDNA methylation array (`EPIC` / array-level methylation features) | Breast subtype classification from methylation signatures | supplied methylated/unmethylated signal matrix -> beta-like signal summary -> heatmap / projection | Native now for supplied matrix | [GEO GSE214344](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE214344) | Locally validated on the released `GSE214344_MatrixSignalGEO.txt.gz` matrix. |
| `GSE186573` | Plasma DNA-seq from multi-omics gastrointestinal cancer study | Joint cfDNA profiling in GI cancers | supplied CNV matrix -> standard cfDNA analysis / visualization -> optional raw-file inspection | Native now for supplied CNV matrix | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) | Locally validated on released gene-level CNV CPM / masked-depth matrices; raw LPWGS assumptions still require raw-file inspection. |
| `GSE186575` | Plasma MeDIP-seq from multi-omics gastrointestinal cancer study | GI cancer methylation-enrichment profiling from plasma | supplied methylation matrix -> standard cfDNA analysis / visualization -> optional raw enrichment preprocessing | Native now for supplied methylation matrix | [GEO GSE186575](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186575) | Locally validated on the released promoter-level DNA-Met CPM matrix. |
| `GSE186607` | Umbrella GI cancer plasma multi-omics release | Benchmark multiple blood modalities from one disease collection | dataset-level orchestration across DNA / methylation / RNA subseries | Partial now | [GEO GSE186607](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186607) | Good source if we want a single umbrella accession with several blood-based assays. |
| `msk_access_2021` | MSK-IMPACT and MSK-ACCESS mixed tumor / cfDNA targeted sequencing cohort | Validate ctDNA mutation-table ingestion, VAF parsing, sample/gene summaries, and cautious variant reporting | raw-signal variant/VAF visualization -> raw-signal variant/VAF numeric analysis | Native now for public cBioPortal mutation-table subset | [cBioPortal msk_access_2021](https://www.cbioportal.org/study/summary?id=msk_access_2021) | Locally validated on 2025 MSK-ACCESS-style mutation rows from 580 samples filtered from the public cBioPortal mutation profile. |
| `GSE186573` | Plasma DNA-seq in GI cancers | Mutation and sequence-derived blood profiling | supplied CNV matrix route now; variant or coverage route only when appropriate released objects are present | Native now for supplied CNV matrix | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) | Same accession appears above because it can support several DNA-seq-derived evaluations. |
| `GSE174302` | Plasma cell-free RNA (`cfRNA`) pan-cancer set | Multi-cancer detection from circulating transcript fragments | declared processed-count QC -> independent-count contrast when eligible -> registered exploratory report | Supported processed counts; raw conditional | [GEO GSE174302](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE174302) | The recorded GSE174302 matrix workflow is available; raw sequence methods require their own exact contracts. |
| `GSE136651` | Plasma cfRNA in pancreatic cancer | Early pancreatic cancer detection from plasma transcriptome | inspected processed gene-abundance tables -> scale/assay-aware matrix QC | Processed-table route; supplied table/track scope | [GEO GSE136651](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE136651) | Inspected archive: two processed TSV.GZ members; not integer-count or FASTQ proof. |
| `GSE182824` | Plasma cfRNA across HCC, multiple myeloma, and healthy donors | Multi-condition cfRNA classification | inspected bigWig track QC; source-declared bigWig signal route | Track-level route; supplied table/track scope | [GEO GSE182824](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE182824) | Inspected archive: 90 bigWig tracks; a RAW.tar label does not establish reads/counts. |

## Research input review

For paired multiomics, use the supplied GSE186607 longRNA/miRNA views only after reviewing participant and view identity; the retained study evidence separates 26 training and 9 held-out subjects. For cfRNA peak work, the established source-core evidence uses two bounded N03-derived inputs from [GSE238204](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE238204), rather than an entire cohort. The [capabilities page](capability-status.md) explains established workflows and each available research subset's real-input review needs.

Use supplied files without rewriting zeros, missing observations or source labels. Public access, correct file parsing and a publication's reported accuracy do not establish independent patient counts, resource redistribution rights or clinical performance for a new analysis.

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>

# 公开液体活检数据集目录

以下公开研究提供适合已声明 Liquid Agent 工作流的输入示例。生物学目标描述原研究，而非已验证的产品预测。分析前请核查真实发布文件、检测尺度、样本身份、参考及使用权利。可访问性与下载状态会变化；链接指向原始研究。

## 用户提供的表、区间与轨道

下表按具体输入表示记录。处理后丰度表、轨道与原始读段各有独立的[输入契约](upgrade-method-contracts.md)。

| 数据集/登录号 | 模态/检测 | 原研究目标 | 支持的输入路径 | 输入范围 | 原始来源 | 说明 |
| --- | --- | --- | --- | --- | --- | --- |
| `GSE243474` | 血浆 cfDNA 表观基因组分析（`cfChIP` 类/`cfMeDIP` 类区间数据） | 从血浆表观基因组信号进行癌症分型和 HER2 相关分层 | `blood_preprocessing` -> `blood_encoding`（`cfchip_seq` / `cfmedip_seq`）-> 标准 `cfdna_analysis` / `cfdna_visualization` -> 原始信号套件 | 当前原生支持 | [GEO GSE243474](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE243474) | 这是开发期间使用最多的队列。 |
| `GSE280708` | 易位性肾细胞癌血浆 cfDNA 表观基因组分析 | 从血浆染色质类信号进行无创亚型/生物学读出 | `blood_preprocessing` -> `cfchip_seq` 类编码 -> 分组 cfDNA 分析/原始信号分析 | 当前原生支持 | [GEO GSE280708](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE280708) | 适合在相似信号结构下测试另一疾病领域。 |
| `GSE291318` | 晚期前列腺癌血浆 cfDNA 表观基因组/染色质状态分析 | 从血浆检测谱系可塑性/治疗后转化 | `blood_preprocessing` -> 表观基因组血液信号编码 -> cfDNA 分析/原始信号审阅 | 当前原生支持 | [GEO GSE291318](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE291318) | 适合对纵向和带表型标签的血浆表观基因组工作流进行压力测试。 |
| `GSE171434` | 用于转录因子/核小体动态的血浆 cfDNA 测序 | 从 TF 结合位点周围的 cfDNA 片段化推断组织来源或调控活性 | 原始信号套件 -> 自定义区域中心分析 -> 可选序列编码 | 首轮 bigWig 原始信号审阅当前原生支持 | [GEO GSE171434](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE171434) | 已在 12 个 BED.GZ 片段中心文件和 6 条 bigWig 轨道上完成本地验证；响应较快的首轮路径选择轻量代表性 bigWig，并写出数值摘要、PNG 图、CSV 摘要和浏览器轨道清单。 |
| `GSE71378` | 血浆 cfDNA 核小体足迹/片段化研究 | 检测循环 DNA 中的核小体和组织来源足迹 | `blood_preprocessing` -> 原始信号片段组学 -> 轨道/足迹摘要；长度要求合格分子 | 当前部分支持 | [GEO GSE71378](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE71378) | 可作为经典片段化基准和健康对照参考。 |
| `GSE150468` | 胰腺癌血浆 cfDNA 甲基化（`MBD-seq` 类富集甲基化组） | 从 cfDNA 甲基化信号进行早期检测/分类 | 检测特定预处理 -> 表观基因组区域摘要 -> cfDNA 分析 | 当前部分支持 | [GEO GSE150468](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE150468) | 最好作为甲基化富集数据处理，而不是通用区间文件。 |
| `GSE214344` | 乳腺癌血浆 cfDNA 甲基化芯片（`EPIC` / 芯片级甲基化特征） | 从甲基化特征进行乳腺癌亚型分类 | 已提供甲基化/未甲基化信号矩阵 -> beta 类信号摘要 -> 热图/投影 | 已提供矩阵当前原生支持 | [GEO GSE214344](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE214344) | 已在发布的 `GSE214344_MatrixSignalGEO.txt.gz` 矩阵上完成本地验证。 |
| `GSE186573` | 胃肠道癌症多组学研究中的血浆 DNA-seq | 胃肠道癌症联合 cfDNA 分析 | 已提供 CNV 矩阵 -> 标准 cfDNA 分析/可视化 -> 可选原始文件检查 | 已提供 CNV 矩阵当前原生支持 | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) | 已在发布的基因级 CNV CPM/掩蔽深度矩阵上完成本地验证；原始 LPWGS 假设仍需检查原始文件。 |
| `GSE186575` | 胃肠道癌症多组学研究中的血浆 MeDIP-seq | 从血浆进行胃肠道癌症甲基化富集分析 | 已提供甲基化矩阵 -> 标准 cfDNA 分析/可视化 -> 可选原始富集数据预处理 | 已提供甲基化矩阵当前原生支持 | [GEO GSE186575](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186575) | 已在发布的启动子级 DNA-Met CPM 矩阵上完成本地验证。 |
| `GSE186607` | 胃肠道癌症血浆多组学总系列 | 对同一疾病样本集中的多种血液模态进行基准测试 | 对 DNA/甲基化/RNA 子系列进行数据集级编排 | 当前部分支持 | [GEO GSE186607](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186607) | 需要一个包含多种血液检测的总登录号时很有价值。 |
| `msk_access_2021` | MSK-IMPACT 和 MSK-ACCESS 混合肿瘤/cfDNA 靶向测序队列 | 验证 ctDNA 突变表导入、VAF 解析、样本/基因摘要和谨慎的变异报告 | 原始信号变异/VAF 可视化 -> 原始信号变异/VAF 数值分析 | 公共 cBioPortal 突变表子集当前原生支持 | [cBioPortal msk_access_2021](https://www.cbioportal.org/study/summary?id=msk_access_2021) | 已对从公共 cBioPortal 突变概况筛出的 580 个样本、2025 条 MSK-ACCESS 类突变记录完成本地验证。 |
| `GSE186573` | 胃肠道癌症血浆 DNA-seq | 突变和序列衍生血液分析 | 目前使用已提供 CNV 矩阵路径；仅在发布对象适当时使用变异或覆盖度路径 | 已提供 CNV 矩阵当前原生支持 | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) | 同一登录号也出现在前表，因为它可以支持多种 DNA-seq 衍生评估。 |
| `GSE174302` | 血浆游离 RNA（`cfRNA`）泛癌数据集 | 从循环转录本片段进行多癌种检测 | 声明处理计数 QC -> 合格独立计数对比 -> 注册探索报告 | 支持处理计数；原始有条件 | [GEO GSE174302](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE174302) | 已有 GSE174302 矩阵实操；原序列方法另需精确契约。 |
| `GSE136651` | 胰腺癌血浆 cfRNA | 从血浆转录组早期检测胰腺癌 | 已检查基因丰度表 -> 尺度/检测感知矩阵 QC | 处理表路径；原始未取得 | [GEO GSE136651](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE136651) | 已检查归档含两个处理 TSV.GZ；不证明整数计数或 FASTQ。 |
| `GSE182824` | HCC、多发性骨髓瘤和健康供者血浆 cfRNA | 多种状态的 cfRNA 分类 | 已检查 bigWig 轨道 QC；原始/序列模型不可用 | 轨道路径；原始未取得 | [GEO GSE182824](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE182824) | 已检查归档含 90 个 bigWig；RAW.tar 名称不证明读段/计数。 |

## 研究输入复核

配对多组学使用 GSE186607 提供的 longRNA/miRNA 视图前，应核查受试者与视图身份；保留的研究证据区分 26 位训练与 9 位留出受试者。cfRNA 峰检测已建立的 source-core 证据采用 [GSE238204](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE238204) 的两份有界 N03 衍生输入，范围是这些输入而非整个队列。[功能说明](capability-status.md)介绍稳定流程及各可用研究子集的真实输入复核要求。

保留原文件的零值、缺失观察与来源标签。公开访问、正确解析和论文报告的准确率，不等于新的分析已确认独立患者数、资源再分发权利或临床表现。
