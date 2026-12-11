<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Scientific figures and publication exports

LiquidBiopsy Agent uses a shared presentation style for its supported liquid-biopsy figures. It keeps the existing workbench and report interactions: view a PNG in Results, inspect or select a region, ask a question, and export a publication variant when needed. Existing interactive figures remain available.

Figure labels are English by default. Changing the workbench or documentation language does not translate figures, stored reports or scientific data, and does not set the model's response language.

## What the shared style preserves

The `liquid-scientific-2` style keeps established figure dimensions and uses a white background, larger axis labels, tick labels and legends, restrained grid lines and colours chosen for the variable's meaning. Categories use labels, markers or line styles as additional cues. Ordered measurements use sequential colours; signed differences can use a diverging scale. Missing values remain distinct from measured zero where the plotted source retains them; styling cannot recover a missing-value mask discarded by earlier processing.

Appearance changes retain the underlying measurements, sample and feature identities, ordering, histogram bins, normalization, PCA coordinates, training/held-out split, fitted results, uncertainty and missing observations. Axis labels and captions must retain the actual units and interpretation limits. A colour change, cleaner layout or larger export does not improve a method's validation tier or establish clinical utility.

Before sharing a figure, inspect the exported file at its intended size. Check that labels and legends are readable, annotations do not overlap data, comparable panels retain the appropriate scales, and the caption identifies the denominator and any displayed subset. A palette name or a DPI value alone does not establish accessibility or compliance with a journal's requirements.

## Export an existing result

Open the existing figure in Results, choose **PNG**, **SVG** or **PDF** and **300**, **600** or **900 DPI**, then click **Export**. The browser opens a **Save** picker where supported; otherwise it uses its normal save/download behaviour. There is one export action, with no separate download step.

The export keeps the figure's saved physical dimensions, aspect ratio and font sizes. No width, height or font-size entry is needed. You can also ask in the conversation, for example:

> Export this existing figure as a 600 DPI PNG. Keep its scientific values, original size and source provenance unchanged.

The agent uses the registered figure and the supported `export_figure` tool. This is a presentation action: it reuses the saved display source and does not re-fit a model, rerun PCA, repeat a contrast or start another scientific analysis. Each export has a separate output and provenance; the original figure, report and completed task remain available.

The quick export controls are:

| Setting | Supported behaviour |
| --- | --- |
| Format | PNG, SVG or PDF |
| Resolution | 300 DPI by default; choose 300, 600 or 900 DPI within the pixel budget |
| Export | Save through the browser's supported file picker or native save/download path |

For a specific publication requirement, an explicit natural-language request may use additional settings supported by the current tool contract, such as physical size, font size or palette. Keep the original aspect ratio and the meaning of continuous or diverging scales. Retained raster layers may not support the same colour or text edits as vector elements. An export can be refused when it exceeds the supported pixel budget or an explicitly requested change would make labels too small or distort the frozen geometry. A higher resolution does not require reducing the figure's physical size or its text.

PNG is the normal report preview. SVG and PDF preserve available vector elements, but an image or a rasterized layer remains raster content. They are not guaranteed to be fully editable, and a higher DPI cannot recover detail absent from such a layer. The defaults are a general starting point; check the intended journal's current requirements separately.

## Provenance, old figures and selected regions

New previews retain a verified frozen display source. The PNG contains only its source digest; private display records are stored locally in the conversation-owned `.figure_sources` location and follow the conversation's deletion lifecycle. These records support replay of the saved graphics. The original numerical tables remain the scientific source of truth.

Earlier frozen previews keep their saved type sizes when exported. A supported source-based redraw creates a separate figure with the current style; it leaves the historical image and screenshots unchanged.

Historical assay PCA previews can be redrawn from their saved `projection.csv` scores, without recomputing PCA. Historical assay heatmaps require `heatmap_values.csv` and the verified original map declaring the feature z-score transform; their saved order and ±3 colour limits are retained. These two paths create a separate cached display and leave the historical files unchanged. When an original exact map exists, version-three provenance binds the new layout to the same unchanged table and saved coordinates.

Other historical figures without a frozen source remain readable and can be discussed, but cannot acquire an exact redraw source from their pixels. Keep the original image and use compatible registered numerical outputs if a separately supported new plot is required. Do not infer missing counts, coordinates or uncertainty from a screenshot.

Existing version-one region mappings remain valid under their original provenance checks. An exported mapped PNG can use version-two provenance that references its original figure and unchanged source table within the same conversation. Mark centres are recalculated for the new pixel geometry. A selection still means mapped mark centres inside the rectangle, rather than every shape touched by its border. A display replay does not create a mapping for an unmapped figure; use the selection tool's actual count, units and source identities before a numerical follow-up.

## Existing interactive plots and external images

Continue using the current interactive figures where available. To discuss an existing Plotly figure visually, attach its exported PNG/JPEG or a screenshot through the ordinary image controls. Up to four images can accompany one question; see [Images and Result Follow-ups](images-and-result-actions.md) for the supported image formats, limits and region controls.

An uploaded screenshot supports visual interpretation and comparison. Exact sample identities, numerical selections or a new statistical result still require the appropriate registered data and provenance. A screenshot does not supply an interactive figure's hidden values or a local frozen export source.

## Software credits

The development figure-design workflow was informed by Scientific Agent Skills: Kassis, T., Agarwal, V., He, Y., Patel, D., and Brueckner, A. M. (2026), *Scientific Agent Skills: A Library of Procedural Knowledge for Research Agents*. [arXiv record](https://arxiv.org/abs/2609.00065), [DOI: 10.48550/arXiv.2609.00065](https://doi.org/10.48550/arXiv.2609.00065). This acknowledgement concerns software guidance; it is separate from the liquid-biopsy method bibliography and does not validate the project's analyses.

<!-- BEGIN CHINESE TRANSLATION -->

---
<a id="chinese"></a>

# 科研图表与论文导出

LiquidBiopsy Agent 为已支持的液体活检图表使用共享显示规范，并延续现有工作台和报告操作：在结果中查看 PNG、检查或选择区域、提问，并在需要时导出论文用版本。既有交互图继续可用。

科学图表标签默认使用英文。切换工作台或文档语言不会翻译已有图表、报告或科研数据，也不会设置模型回复语言。

## 共享样式保留什么

`liquid-scientific-2` 保持既定图像尺寸，使用白底、更大的坐标轴标签、刻度文字和图例、克制的网格，以及符合变量含义的配色。类别同时通过标签、点形或线型区分；有序测量使用顺序色，有正负含义的差异可使用发散色。绘图源仍保留的缺失值与实测零值保持区别；样式无法恢复先前处理已经丢弃的缺失标记。

外观调整保留原始测量、样本和特征身份、顺序、直方图分箱、归一化、PCA 坐标、训练/保留集划分、拟合结果、不确定性和缺失观察。坐标标签与图注必须保留实际单位和解释边界。换色、改善布局或增大导出尺寸不会提高方法验证等级，也不能证明临床用途。

分享前，应按实际使用尺寸检查导出文件：标签和图例是否可读，注释是否遮挡数据，可比较的面板是否使用恰当尺度，图注是否说明分母与显示子集。色板名称或 DPI 本身不能证明无障碍可读性或期刊合规。

## 导出现有结果

在结果中打开已有图表，选择 **PNG**、**SVG** 或 **PDF**，再选择 **300**、**600** 或 **900 DPI**，点击**导出**。浏览器支持时会打开系统 **Save（保存）**选择器；否则使用浏览器原生的保存或下载方式。整个过程只有一个导出操作，无需再点单独的下载按钮。

导出保留图表已保存的物理尺寸、纵横比和字号，无需填写宽度、高度或字号。也可以在对话中请求，例如：

> 将这张已有图导出为 600 DPI PNG，保持科学数值、原始尺寸和来源关系。

Agent 使用已登记图表和支持的 `export_figure` 工具。这是显示层操作：复用保存的绘图源，不重新拟合模型、不重跑 PCA、不重新做统计对比，也不启动另一项科学分析。每次导出创建独立输出与来源记录；原图、报告及已完成任务继续保留。

快捷导出控件包括：

| 设置 | 支持范围 |
| --- | --- |
| 格式 | PNG、SVG 或 PDF |
| 分辨率 | 默认 300 DPI；在像素预算内选择 300、600 或 900 DPI |
| 导出 | 使用浏览器支持的文件选择器或原生保存、下载方式 |

若有具体投稿要求，可以通过明确的自然语言请求使用当前工具契约支持的额外设置，例如物理尺寸、字号或配色；应保留原始纵横比及连续、发散色阶的科学含义。保留的栅格图层可能无法像矢量元素一样改色或编辑文字。超出像素预算，或显式调整后使文字过小、扭曲冻结图形的请求会被拒绝。提高分辨率不需要缩小图表的物理尺寸或文字。

报告通常使用 PNG 预览。SVG、PDF 保留可用的矢量元素，但图像或已栅格化图层仍是栅格内容，因此不保证所有元素都可编辑；提高 DPI 也不能补回原图层没有的细节。默认设置仅为通用起点，目标期刊的最新要求仍需单独核对。

## 来源、历史图与选区

新预览保存经过验证的冻结显示源。PNG 中只记录源摘要；私有显示记录保存在本地、归属本对话的 `.figure_sources` 位置，并随对话删除流程回收。这些记录用于重放保存的图形，原始数值表仍是科学结果的权威来源。

较早的冻结预览在导出时保留已保存字号。受支持的源数据重绘会用当前样式创建独立图表，历史图像及截图保持不变。

历史 assay PCA 预览可复用已保存的 `projection.csv` 坐标重绘，不重新计算 PCA。历史 assay 热图需要 `heatmap_values.csv` 和声明特征 z-score 变换的已验证原始映射，保留既有顺序及 ±3 色阶。这两条路径创建独立的缓存显示，不修改历史文件。存在原始精确映射时，第三版来源关系把新布局绑定到同一份未改变的源表及既有坐标。

其他没有冻结源的历史图仍可查看和讨论，但不能凭像素补出精确重绘源。应保留原图；若另一个已支持的绘图操作需要新图，应使用兼容的已登记数值结果。不得从截图猜出缺失的计数、坐标或不确定性。

既有第一版选区映射继续使用原有来源校验。导出的已映射 PNG 可以使用第二版来源关系，引用同一对话内的原图及未改变的源表，并按新图像的像素几何重新计算标记中心。选区仍表示矩形内的已映射标记中心，不是所有接触矩形边缘的形状。显示重放不会为未映射图自动创造映射；数值追问应读取选区工具返回的实际计数、单位和来源身份。

## 既有交互图与外部图片

已提供的交互图继续按原方式使用。若要从视觉上讨论已有 Plotly 图，可以通过普通图片控件添加其导出的 PNG/JPEG 或截图。一个问题最多可带四张图片；支持格式、限制及选区操作见[图片与结果追问](images-and-result-actions.md)。

上传截图可以用于视觉解释和对比。精确样本身份、数值选区或新的统计结果仍需要相应的已登记数据和来源。截图不包含交互图隐藏的全部数值，也不会自动提供本地冻结导出源。

## 软件致谢

开发中的图表设计流程参考了 Scientific Agent Skills：Kassis, T., Agarwal, V., He, Y., Patel, D., and Brueckner, A. M.（2026），*Scientific Agent Skills: A Library of Procedural Knowledge for Research Agents*。[arXiv 记录](https://arxiv.org/abs/2609.00065)，[DOI: 10.48550/arXiv.2609.00065](https://doi.org/10.48550/arXiv.2609.00065)。这是软件指导来源的致谢，与液体活检方法文献目录分开，不构成对本项目分析的验证。
