<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Liquid Agent Skills

The 44 maintained packages comprise five orchestration, twenty shared-method and nineteen assay-specialist skills. `analysis-strategy` and `method-validation` are selected when relevant; they do not create mandatory ancestors or grant execution.

These packages are application functionality and remain in the project, not on
the dataset disk. `orchestration/` manages intent and assay routing, `shared/`
contains reusable scientific methods, and `assays/` contains data-type guidance.
Logical inheritance is declared by `metadata.parent` in each `SKILL.md`.

Locally learned packages use `skills/` in the selected personal-information directory. `liquid-agent skills root` reports the exact root; an older git-ignored project `user/` library is not silently moved. They require review,
cannot override maintained skills by name, and must not contain credentials.

See [Professional Skill Library](../docs/guides/professional-skills.md) for the
catalog, loading contract, commands and evidence sources. See [V0.2 technical notes](../docs/releases/v0.2.md) for the current functional update.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# Liquid Agent Skills（中文）

44 项维护中的技能包括五项统筹、二十项共享方法和十九项检测专家。`analysis-strategy` 与 `method-validation` 按需选择，不强制新增祖先，也不授权执行。

这些技能包属于应用的功能性内容，保存在项目中，而不是数据盘上。`orchestration/` 负责用户意图管理和检测类型路由，`shared/` 包含可复用的科学分析方法，`assays/` 包含各类数据的专业指导。逻辑继承关系由各个 `SKILL.md` 中的 `metadata.parent` 声明。

本地学习技能保存在所选个人信息目录的 `skills/` 中；`liquid-agent skills root` 显示实际位置。不会静默迁移以前被 Git 忽略的项目 `user/` 库。它们需要经过审查，不能通过同名方式覆盖维护中的技能，也不能包含凭据。

有关目录、加载约定、命令和证据来源，请参阅[专业技能库](../docs/guides/professional-skills.md)。当前功能更新见 [V0.2 技术记录](../docs/releases/v0.2.md)。
