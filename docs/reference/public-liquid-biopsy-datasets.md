<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Public Liquid-Biopsy Dataset Reference

This catalog lists liquid-biopsy datasets and discovery resources by assay, study focus and input format. It includes public resources and an explicitly marked controlled-access cohort.

Use the source repository pages to inspect the available files, sample metadata, reference genome and access conditions before choosing a dataset. Study-level assay descriptions do not establish that every listed file is suitable for every analysis. This catalog is a resource reference; it does not state which analyses are currently executable in Liquid Agent. See the [capability matrix](capability-matrix.md) for the supported product surface.

The resource descriptions below retain the catalog information recorded on `2026-06-20`. Availability and access conditions have not been rechecked for this edition.

These resources are for research. A dataset's diagnostic or classification study focus does not establish clinical validity for a new analysis or cohort.

## cfDNA epigenomic, fragmentomic and WGS-style datasets

| Dataset / accession | Modality / assay | Study focus | Source page |
| --- | --- | --- | --- |
| `GSE243474` | Plasma cfDNA epigenomic profiling (`cfChIP`-like / `cfMeDIP`-like interval data) | Cancer subtyping and HER2-related stratification from plasma epigenomic signals | [GEO GSE243474](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE243474) |
| `GSE280708` | Plasma cfDNA epigenomic profiling in translocation renal cell carcinoma | Non-invasive subtype / biology readout from plasma chromatin-style signals | [GEO GSE280708](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE280708) |
| `GSE291318` | Plasma cfDNA epigenomic / chromatin-state profiling in advanced prostate cancer | Detect lineage plasticity / treatment-emergent transformation from plasma | [GEO GSE291318](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE291318) |
| `GSE171434` | Plasma cfDNA sequencing for transcription-factor / nucleosome dynamics | Infer tissue-of-origin or regulatory activity from cfDNA fragmentation around TF binding sites | [GEO GSE171434](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE171434) |
| `GSE71378` | Plasma cfDNA nucleosome-footprint / fragmentation study | Detect nucleosome and tissue-of-origin footprints in circulating DNA | [GEO GSE71378](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE71378) |
| `GSE150468` | Pancreatic cancer plasma cfDNA methylation (`MBD-seq`-style enrichment methylome) | Early detection / classification from cfDNA methylation signals | [GEO GSE150468](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE150468) |
| `GSE214344` | Breast cancer plasma cfDNA methylation array (`EPIC` / array-level methylation features) | Breast subtype classification from methylation signatures | [GEO GSE214344](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE214344) |
| `GSE149438` | Plasma targeted bisulfite sequencing (`EpiPanGI-Dx`) | Detect gastrointestinal cancers from targeted methylation panels | [GEO GSE149438](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE149438) |
| `GSE186573` | Plasma DNA-seq from multi-omics gastrointestinal cancer study | Joint cfDNA profiling in GI cancers | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) |
| `GSE186575` | Plasma MeDIP-seq from multi-omics gastrointestinal cancer study | GI cancer methylation-enrichment profiling from plasma | [GEO GSE186575](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186575) |
| `GSE186607` | Umbrella GI cancer plasma multi-omics release | Blood DNA, methylation and RNA subseries from one disease collection | [GEO GSE186607](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186607) |

## ctDNA variant and mutation datasets

| Dataset / accession | Modality / assay | Study focus | Source page |
| --- | --- | --- | --- |
| `PRJNA755808` / `SRP332981` | Plasma targeted ctDNA sequencing in NSCLC | Detect and monitor actionable variants from plasma | [BioProject PRJNA755808](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA755808) |
| `msk_access_2021` | MSK-IMPACT and MSK-ACCESS mixed tumor / cfDNA targeted sequencing cohort | ctDNA mutation and variant allele fraction (VAF) reference | [cBioPortal msk_access_2021](https://www.cbioportal.org/study/summary?id=msk_access_2021) |
| `PRJEB39331` | Plasma targeted cfDNA sequencing in metastatic ER-positive breast cancer | Track ESR1 / PIK3CA and other resistance-associated mutations | [ENA PRJEB39331](https://www.ebi.ac.uk/ena/browser/view/PRJEB39331) |
| `GSE186573` | Plasma DNA-seq in GI cancers | Mutation and sequence-derived blood profiling | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) |

## cfRNA, exosomal RNA and extracellular RNA datasets

| Dataset / accession | Modality / assay | Study focus | Source page |
| --- | --- | --- | --- |
| `GSE174302` | Plasma cell-free RNA (`cfRNA`) pan-cancer set | Multi-cancer detection from circulating transcript fragments | [GEO GSE174302](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE174302) |
| `GSE142987` | Plasma cfRNA in hepatocellular carcinoma | HCC detection / classification from plasma transcriptomic signal | [GEO GSE142987](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE142987) |
| `GSE136651` | Plasma cfRNA in pancreatic cancer | Early pancreatic cancer detection from plasma transcriptome | [GEO GSE136651](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE136651) |
| `GSE182824` | Plasma cfRNA across HCC, multiple myeloma, and healthy donors | Multi-condition cfRNA classification | [GEO GSE182824](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE182824) |
| `GSE123972` | Plasma liquid-biopsy RNA in HCC | HCC detection from plasma RNA features | [GEO GSE123972](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE123972) |
| `GSE100207` | Blood / plasma exosomal RNA in HCC | HCC detection from extracellular vesicle transcript content | [GEO GSE100207](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE100207) |
| `GSE186587` | Plasma long-RNA sequencing in GI cancers | GI cancer detection from circulating long RNAs | [GEO GSE186587](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186587) |
| `GSE186595` | Plasma miRNA sequencing in GI cancers | GI cancer detection from circulating small RNAs | [GEO GSE186595](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186595) |
| `GSE104251` | Serum exosomal miRNA in HCC / cirrhosis / controls | Diagnostic and differential classification via EV miRNA | [GEO GSE104251](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE104251) |
| `GSE137140` | Serum miRNA sequencing in lung cancer | Large-scale lung cancer detection from serum miRNAs | [GEO GSE137140](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE137140) |

## CTC and other cell-based blood liquid-biopsy datasets

| Dataset / accession | Modality / assay | Study focus | Source page |
| --- | --- | --- | --- |
| `GSE160314` / `PRJNA672935` | Breast-cancer circulating tumor cell (`CTC`) targeted RNA sequencing | Characterise CTC heterogeneity and clinically relevant expression programs | [GEO GSE160314](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE160314) / [BioProject PRJNA672935](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA672935) |

## Discovery hubs and reference resources

These resources aggregate studies, metadata or processed signals rather than representing one cohort. Check the underlying study and file descriptions when selecting data.

| Resource | Contents | Source page |
| --- | --- | --- |
| `FinaleDB` | Public cfDNA fragmentation / WGS-derived fragmentomic profiles | [FinaleDB](https://finaledb.research.cchmc.org/) |
| `NucPosDB` | Curated nucleosomics / cfDNA studies and metadata | [NucPosDB](https://generegulation.org/cfdna/) |
| `exoRBase` | Blood extracellular-vesicle RNA resource (mRNA / lncRNA / circRNA) | [exoRBase](http://www.exorbase.org/) |
| `ctcRbase` | Curated CTC transcriptome database | [ctcRbase](http://www.origin-gene.cn/database/ctcRbase/home.php) |

## Access conditions and additional resource pointers

The table records resource access types and assay families. Controlled access is not an unrestricted public download; obtain data under the source repository’s application conditions.

| Dataset / accession | Research signal families | Access type | Source page |
| --- | --- | --- | --- |
| `PRJNA396639` / `SRP132694` | CNV, tumor fraction, optional fragmentomics | Controlled access (`dbGaP`) | [SRA SRX3681474 example run](https://www.ncbi.nlm.nih.gov/sra/SRX3681474) / [BioProject PRJNA396639](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA396639) |
| `PRJNA471637` | Fragmentomics, nucleosome profiling, optional CNV-style exploratory summaries | Public | [BioProject PRJNA471637](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA471637) |
| `PRJNA543358` | Fragmentomics | Public mirror / discovery point | [CNGBdb PRJNA543358](https://db.cngb.org/data_resources/project/PRJNA543358) |
| `GSE149438` | Methylation | Public | [GEO GSE149438](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE149438) |
| `GSE214344` | Methylation | Public | [GEO GSE214344](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE214344) |
| `GSE150468` | Methylation | Public | [GEO GSE150468](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE150468) |
| `GSE186575` | Methylation | Public | [GEO GSE186575](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186575) |
| `GSE171434` | Fragmentomics, regulatory-footprinting | Public | [GEO GSE171434](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE171434) |
| `GSE71378` | Fragmentomics | Public | [GEO GSE71378](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE71378) |

## Single assays and multiple signal families

Fragmentomics and CNV can derive from low-pass or whole-genome cfDNA sequencing, subject to read information, coverage and processed format. Methylation requires an appropriate assay. The genome-wide distribution of low-pass WGBS can inform exploration of multiple signals, with attention to bisulfite-induced bias. A multi-omics umbrella series may use different child subseries rather than a single raw assay. The table describes research suitability of the resources, not a promise of product execution support.

| Dataset / accession | Fragmentomics | Methylation | CNV | One raw assay for all three? | Interpretation and limits |
| --- | --- | --- | --- | --- | --- |
| `PRJCA001372` / `CRA001537` | Yes, with caveat | Yes | Partial to Yes | **Yes** | Low-pass plasma cfDNA WGBS for HCC surveillance. Methylation is the primary task; fragmentomics must account for WGBS-induced bias. CNV-style summaries depend on genome-wide coverage and may be exploratory. |
| `GSE186607` umbrella series | Partial | Partial | Partial | **Not from one child dataset** | The umbrella GI liquid-biopsy series spans several blood modalities. At the **series** level it can support all three families, but usually through different child subseries rather than one unified assay. |
| `PRJNA396639` / `SRP132694` | Partial | No | Yes | No | Controlled-access ultra-low-pass WGS cfDNA cohort for CNV and some fragmentomics research; it does not provide methylation directly. |
| `GSE71378` | Yes | No | Partial | No | Strong fragmentomics dataset; only secondary CNV-style exploration is realistic. |
| `GSE171434` | Yes | No | Partial | No | Good for fragmentation / TF-footprinting, not for direct methylation. |
| `PRJNA471637` | Yes | No | Partial | No | Useful fragmentomics reference with possible shallow CNV-style coverage summaries. |
| `PRJNA543358` | Yes | No | Partial | No | Fragmentomics-oriented public mirror; not a methylation dataset. |
| `GSE150468` | No | Yes | No | No | Methylation-enrichment dataset; not a natural CNV or fragmentomics benchmark. |
| `GSE149438` | No | Yes | No | No | Targeted methylation dataset; strong for methylation, weak for the other two. |
| `GSE214344` | No | Yes | No | No | Array methylation; inspect the supplied EPIC-like signal matrix. |
| `GSE186575` | No | Yes | No | No | MeDIP-style plasma methylation; inspect the released promoter-level methylation matrix. |

## Input formats and interpretation limits

The table lists raw or processed input types described for these resources. Confirm formats marked as likely on the source page. A processed matrix is not equivalent to raw sequencing data, and signal tracks, fragment-center files and full fragment reads support different questions. Keep the assay identity: enrichment methylation, targeted bisulfite sequencing, EPIC arrays and WGBS are not interchangeable inputs.

| Dataset / accession | Described input types | Fragmentomics relevance | Methylation subtype | CNV / LPWGS interpretation limits |
| --- | --- | --- | --- | --- |
| `GSE71378` | likely `FASTQ` / aligned `BAM` plus processed coverage / peak-style files | **Yes** | None | Not true `LPWGS` by design; only secondary exploratory coverage summaries |
| `GSE171434` | BED.GZ fragment-center files and bigWig genome-wide signal tracks | **Yes** | None | Not confirmed `LPWGS`; treat CNV as secondary exploratory only |
| `PRJNA471637` | likely paired-end `FASTQ` and standard alignment outputs | **Yes** | None | Not explicitly `LPWGS`, but genome-wide sequencing can support coarse CNV-style summaries |
| `PRJNA543358` | likely mirrored sequencing archives or processed fragmentomic resources through CNGBdb | **Yes** | None | Not a canonical `LPWGS` benchmark |
| `FinaleDB` | processed fragment profiles, coverage tracks, WPS-style summaries, fragment counts | **Yes** | None | Partial only |
| `NucPosDB` | metadata tables and links out to primary studies rather than one standard raw bundle | **Yes**, as discovery layer | None | No |
| `PRJNA396639` / `SRP132694` | `FASTQ` / `BAM`-style shallow or ultra-low-pass WGS inputs, plus controlled-access metadata | Partial | None | **Yes: true LPWGS / ULPWGS-style plasma CNV dataset** |
| `GSE186573` | processed gene-level DNA-CNV CPM and masked-depth matrices; raw sequencing may need separate inspection | Partial | None | Supplied CNV signal matrix; the matrix alone does not establish inputs for a raw LPWGS/ULPWGS tumor-fraction analysis. |
| `GSE150468` | likely `FASTQ` plus processed enrichment regions / count tables | No | **MBD-seq / methylation-enrichment sequencing** | No |
| `GSE186575` | processed promoter-level DNA-Met CPM matrix; raw enrichment files may need separate inspection | No | **MeDIP-seq / cfDNA methylation-enrichment** | No |
| `GSE149438` | raw targeted-bisulfite `FASTQ` plus targeted methylation count tables | No | **Targeted bisulfite sequencing panel** | No |
| `GSE214344` | processed EPIC-like methylated / unmethylated signal matrix and possibly array-native files (`IDAT` / beta values) | No | **EPIC array** | No |
| `PRJCA001372` / `CRA001537` | low-pass `WGBS` `FASTQ` / alignment-derived methylation calls / genome-wide coverage | **Yes, with caution** | **Whole-genome bisulfite sequencing (low-pass WGBS)** | Potential coverage-derived CNV exploration; account for the WGBS assay rather than treating it as ordinary LPWGS. |
| `GSE186607` umbrella series | mixed child-series inputs across DNA-seq, MeDIP-seq, cfRNA, and related assays | Partial | Mixed, child-series dependent | Mixed, child-series dependent |

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# 公共液体活检数据集参考

本目录按检测类型、研究目标和输入格式列出液体活检数据集及数据发现资源。除公开资源外，也包含明确标注为受控访问的队列。

选择数据集前，请查看来源仓库页面，检查可用文件、样本元数据、参考基因组和访问条件。研究层面的检测描述不代表所列文件都适合每一种分析。本目录用于查找资源，不用于声明 Liquid Agent 当前可执行的分析能力。产品支持范围请参阅[能力矩阵](capability-matrix.md)。

下述资源描述沿用目录在 `2026-06-20` 记录的信息。本次整理未重新核实资源的最新可用性或访问条件。

这些资源用于研究。研究中的诊断或分类目标，不代表新的分析或队列已经具有临床有效性。

## cfDNA 表观基因组、片段组学和 WGS 类数据集

| 数据集/登录号 | 模态/检测 | 研究目标 | 来源页面 |
| --- | --- | --- | --- |
| `GSE243474` | 血浆 cfDNA 表观基因组分析（`cfChIP` 类/`cfMeDIP` 类区间数据） | 从血浆表观基因组信号进行癌症分型和 HER2 相关分层 | [GEO GSE243474](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE243474) |
| `GSE280708` | 易位性肾细胞癌血浆 cfDNA 表观基因组分析 | 从血浆染色质类信号进行无创亚型/生物学读出 | [GEO GSE280708](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE280708) |
| `GSE291318` | 晚期前列腺癌血浆 cfDNA 表观基因组/染色质状态分析 | 从血浆检测谱系可塑性/治疗后转化 | [GEO GSE291318](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE291318) |
| `GSE171434` | 用于转录因子/核小体动态的血浆 cfDNA 测序 | 从 TF 结合位点周围的 cfDNA 片段化推断组织来源或调控活性 | [GEO GSE171434](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE171434) |
| `GSE71378` | 血浆 cfDNA 核小体足迹/片段化研究 | 检测循环 DNA 中的核小体和组织来源足迹 | [GEO GSE71378](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE71378) |
| `GSE150468` | 胰腺癌血浆 cfDNA 甲基化（`MBD-seq` 类富集甲基化组） | 从 cfDNA 甲基化信号进行早期检测/分类 | [GEO GSE150468](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE150468) |
| `GSE214344` | 乳腺癌血浆 cfDNA 甲基化芯片（`EPIC` / 芯片级甲基化特征） | 从甲基化特征进行乳腺癌亚型分类 | [GEO GSE214344](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE214344) |
| `GSE149438` | 血浆靶向亚硫酸氢盐测序（`EpiPanGI-Dx`） | 从靶向甲基化面板检测胃肠道癌症 | [GEO GSE149438](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE149438) |
| `GSE186573` | 胃肠道癌症多组学研究中的血浆 DNA-seq | 胃肠道癌症联合 cfDNA 分析 | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) |
| `GSE186575` | 胃肠道癌症多组学研究中的血浆 MeDIP-seq | 从血浆进行胃肠道癌症甲基化富集分析 | [GEO GSE186575](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186575) |
| `GSE186607` | 胃肠道癌症血浆多组学总系列 | 同一疾病样本集的血液 DNA、甲基化和 RNA 子系列 | [GEO GSE186607](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186607) |

## ctDNA 变异和突变数据集

| 数据集/登录号 | 模态/检测 | 研究目标 | 来源页面 |
| --- | --- | --- | --- |
| `PRJNA755808` / `SRP332981` | NSCLC 血浆靶向 ctDNA 测序 | 从血浆检测和监测可干预变异 | [BioProject PRJNA755808](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA755808) |
| `msk_access_2021` | MSK-IMPACT 和 MSK-ACCESS 混合肿瘤/cfDNA 靶向测序队列 | ctDNA 突变和变异等位基因频率（VAF）参考 | [cBioPortal msk_access_2021](https://www.cbioportal.org/study/summary?id=msk_access_2021) |
| `PRJEB39331` | 转移性 ER 阳性乳腺癌血浆靶向 cfDNA 测序 | 跟踪 ESR1 / PIK3CA 和其他耐药相关突变 | [ENA PRJEB39331](https://www.ebi.ac.uk/ena/browser/view/PRJEB39331) |
| `GSE186573` | 胃肠道癌症血浆 DNA-seq | 突变和序列衍生血液分析 | [GEO GSE186573](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186573) |

## cfRNA、外泌体 RNA 和细胞外 RNA 数据集

| 数据集/登录号 | 模态/检测 | 研究目标 | 来源页面 |
| --- | --- | --- | --- |
| `GSE174302` | 血浆游离 RNA（`cfRNA`）泛癌数据集 | 从循环转录本片段进行多癌种检测 | [GEO GSE174302](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE174302) |
| `GSE142987` | 肝细胞癌血浆 cfRNA | 从血浆转录组信号检测/分类 HCC | [GEO GSE142987](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE142987) |
| `GSE136651` | 胰腺癌血浆 cfRNA | 从血浆转录组早期检测胰腺癌 | [GEO GSE136651](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE136651) |
| `GSE182824` | HCC、多发性骨髓瘤和健康供者血浆 cfRNA | 多种状态的 cfRNA 分类 | [GEO GSE182824](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE182824) |
| `GSE123972` | HCC 血浆液体活检 RNA | 从血浆 RNA 特征检测 HCC | [GEO GSE123972](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE123972) |
| `GSE100207` | HCC 血液/血浆外泌体 RNA | 从细胞外囊泡转录本内容检测 HCC | [GEO GSE100207](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE100207) |
| `GSE186587` | 胃肠道癌症血浆长 RNA 测序 | 从循环长 RNA 检测胃肠道癌症 | [GEO GSE186587](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186587) |
| `GSE186595` | 胃肠道癌症血浆 miRNA 测序 | 从循环小 RNA 检测胃肠道癌症 | [GEO GSE186595](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186595) |
| `GSE104251` | HCC/肝硬化/对照的血清外泌体 miRNA | 通过 EV miRNA 进行诊断和鉴别分类 | [GEO GSE104251](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE104251) |
| `GSE137140` | 肺癌血清 miRNA 测序 | 从血清 miRNA 进行大规模肺癌检测 | [GEO GSE137140](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE137140) |

## CTC 和其他基于细胞的血液液体活检数据集

| 数据集/登录号 | 模态/检测 | 研究目标 | 来源页面 |
| --- | --- | --- | --- |
| `GSE160314` / `PRJNA672935` | 乳腺癌循环肿瘤细胞（`CTC`）靶向 RNA 测序 | 描述 CTC 异质性和临床相关表达程序 | [GEO GSE160314](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE160314) / [BioProject PRJNA672935](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA672935) |

## 数据发现平台与参考资源

这些平台汇集研究、元数据或已处理信号，并非单一队列。下载时仍需检查对应原研究及其文件说明。

| 资源 | 内容 | 来源页面 |
| --- | --- | --- |
| `FinaleDB` | 公共 cfDNA 片段化/WGS 衍生片段组学概况 | [FinaleDB](https://finaledb.research.cchmc.org/) |
| `NucPosDB` | 整理后的核小体组学/cfDNA 研究和元数据 | [NucPosDB](https://generegulation.org/cfdna/) |
| `exoRBase` | 血液细胞外囊泡 RNA 资源（mRNA / lncRNA / circRNA） | [exoRBase](http://www.exorbase.org/) |
| `ctcRbase` | 整理后的 CTC 转录组数据库 | [ctcRbase](http://www.origin-gene.cn/database/ctcRbase/home.php) |

## 访问条件及其他资源入口

下表保留资源的访问类型和检测类别。受控访问不能视为公开可自由下载；请按来源仓库的申请条件获取数据。

| 数据集/登录号 | 研究信号类别 | 访问类型 | 来源页面 |
| --- | --- | --- | --- |
| `PRJNA396639` / `SRP132694` | CNV、肿瘤分数、可选片段组学 | 受控访问（`dbGaP`） | [SRA SRX3681474 示例运行](https://www.ncbi.nlm.nih.gov/sra/SRX3681474) / [BioProject PRJNA396639](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA396639) |
| `PRJNA471637` | 片段组学、核小体概况、可选 CNV 类探索摘要 | 公开 | [BioProject PRJNA471637](https://www.ncbi.nlm.nih.gov/bioproject/PRJNA471637) |
| `PRJNA543358` | 片段组学 | 公共镜像/发现入口 | [CNGBdb PRJNA543358](https://db.cngb.org/data_resources/project/PRJNA543358) |
| `GSE149438` | 甲基化 | 公开 | [GEO GSE149438](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE149438) |
| `GSE214344` | 甲基化 | 公开 | [GEO GSE214344](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE214344) |
| `GSE150468` | 甲基化 | 公开 | [GEO GSE150468](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE150468) |
| `GSE186575` | 甲基化 | 公开 | [GEO GSE186575](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE186575) |
| `GSE171434` | 片段组学、调控足迹 | 公开 | [GEO GSE171434](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE171434) |
| `GSE71378` | 片段组学 | 公开 | [GEO GSE71378](https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE71378) |

## 同一检测与多类信号

片段组学和 CNV 可来自低深度或全基因组 cfDNA 测序，但实际用途取决于读段、覆盖度和处理格式。甲基化还需要相应检测。低深度 WGBS 的全基因组分布可能用于多类信号探索，但需考虑亚硫酸氢盐处理带来的偏倚。多组学总系列也可能使用不同子系列，而非同一份原始检测。下表描述资源层面的研究适用性，不是产品执行能力承诺。

| 数据集/登录号 | 片段组学 | 甲基化 | CNV | 同一原始检测覆盖三类信号？ | 解释与限制 |
| --- | --- | --- | --- | --- | --- |
| `PRJCA001372` / `CRA001537` | 是，但有限制 | 是 | 部分至是 | **是** | 用于 HCC 监测的低深度血浆 cfDNA WGBS。甲基化是主要任务；片段组学需考虑 WGBS 引入的偏倚。CNV 类摘要取决于全基因组覆盖度，且可能属于探索用途。 |
| `GSE186607` 总系列 | 部分 | 部分 | 部分 | **不是来自同一个子数据集** | 胃肠道液体活检总系列覆盖多种血液模态。在**系列**层面可以支持三类分析，但通常来自不同子系列，而非统一检测。 |
| `PRJNA396639` / `SRP132694` | 部分 | 否 | 是 | 否 | 受控访问的超低深度 WGS cfDNA 队列，可研究 CNV 和部分片段组学，但不直接提供甲基化。 |
| `GSE71378` | 是 | 否 | 部分 | 否 | 重要片段组学数据集；CNV 类分析只适合作为次级探索。 |
| `GSE171434` | 是 | 否 | 部分 | 否 | 适合片段化/TF 足迹，不支持直接甲基化。 |
| `PRJNA471637` | 是 | 否 | 部分 | 否 | 实用片段组学参考，可能支持浅层 CNV 类覆盖度摘要。 |
| `PRJNA543358` | 是 | 否 | 部分 | 否 | 片段组学导向的公共镜像，不是甲基化数据集。 |
| `GSE150468` | 否 | 是 | 否 | 否 | 甲基化富集数据集，并非天然适合 CNV 或片段组学的基准。 |
| `GSE149438` | 否 | 是 | 否 | 否 | 靶向甲基化数据集，甲基化适配强，另外两类适配弱。 |
| `GSE214344` | 否 | 是 | 否 | 否 | 芯片甲基化；可查看已提供 EPIC 类信号矩阵。 |
| `GSE186575` | 否 | 是 | 否 | 否 | MeDIP 类血浆甲基化；可查看发布的启动子级甲基化矩阵。 |

## 输入格式与解读限制

下表列出资源可能提供的原始或已处理输入。标注为“可能”的格式需在来源页面核实。已处理矩阵不等同于原始测序数据；信号轨道、片段中心文件和完整片段读段所能回答的问题也不同。请保留检测类型，避免把富集甲基化、靶向亚硫酸氢盐、EPIC 芯片和 WGBS 视为可互换输入。

| 数据集/登录号 | 可能提供的输入 | 片段组学相关性 | 甲基化亚型 | CNV / LPWGS 解读限制 |
| --- | --- | --- | --- | --- |
| `GSE71378` | 可能是 `FASTQ` / 已比对 `BAM`，以及已处理覆盖度/峰类文件 | **是** | 无 | 设计上不是真正 `LPWGS`，仅适合次级探索覆盖度摘要 |
| `GSE171434` | BED.GZ 片段中心文件和 bigWig 全基因组信号轨道 | **是** | 无 | 尚未确认 `LPWGS`；CNV 仅作次级探索 |
| `PRJNA471637` | 可能是双端 `FASTQ` 和标准比对输出 | **是** | 无 | 未明确为 `LPWGS`，但全基因组测序可支持粗粒度 CNV 类摘要 |
| `PRJNA543358` | 可能通过 CNGBdb 获得镜像测序压缩包或已处理片段组学资源 | **是** | 无 | 非典型 `LPWGS` 基准 |
| `FinaleDB` | 已处理片段概况、覆盖度轨道、WPS 类摘要、片段计数 | **是** | 无 | 仅部分 |
| `NucPosDB` | 元数据表和原研究链接，而非统一标准原始文件包 | **是**，作为发现层 | 无 | 否 |
| `PRJNA396639` / `SRP132694` | `FASTQ` / `BAM` 类浅层或超低深度 WGS 输入，以及受控访问元数据 | 部分 | 无 | **是：真正 LPWGS / ULPWGS 类血浆 CNV 数据集** |
| `GSE186573` | 已处理基因级 DNA-CNV CPM 和掩蔽深度矩阵；原始测序可能需单独检查 | 部分 | 无 | 已提供 CNV 信号矩阵；不能仅凭矩阵假定存在原始 LPWGS/ULPWGS 肿瘤分数分析所需数据。 |
| `GSE150468` | 可能是 `FASTQ`，以及已处理富集区域/计数表 | 否 | **MBD-seq / 甲基化富集测序** | 否 |
| `GSE186575` | 已处理启动子级 DNA-Met CPM 矩阵；原始富集文件可能需单独检查 | 否 | **MeDIP-seq / cfDNA 甲基化富集** | 否 |
| `GSE149438` | 原始靶向亚硫酸氢盐 `FASTQ` 和靶向甲基化计数表 | 否 | **靶向亚硫酸氢盐测序面板** | 否 |
| `GSE214344` | 已处理 EPIC 类甲基化/未甲基化信号矩阵，可能还有芯片原生文件（`IDAT` / beta 值） | 否 | **EPIC 芯片** | 否 |
| `PRJCA001372` / `CRA001537` | 低深度 `WGBS` `FASTQ` / 比对衍生甲基化结果/全基因组覆盖度 | **是，但需谨慎** | **全基因组亚硫酸氢盐测序（低深度 WGBS）** | 可能支持基于覆盖度的 CNV 探索；需要考虑 WGBS 检测特性，不能直接当作普通 LPWGS。 |
| `GSE186607` 总系列 | DNA-seq、MeDIP-seq、cfRNA 和相关检测的混合子系列输入 | 部分 | 混合，取决于子系列 | 混合，取决于子系列 |
