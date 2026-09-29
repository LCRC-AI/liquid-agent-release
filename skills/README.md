<a id="english"></a>

[English](#english) | [简体中文](#chinese)

# Liquid Agent Skills

These packages are application functionality and remain in the project, not on
the dataset disk. `orchestration/` manages intent and assay routing, `shared/`
contains reusable scientific methods, and `assays/` contains data-type guidance.
Logical inheritance is declared by `metadata.parent` in each `SKILL.md`.

Locally learned packages default to git-ignored `user/`. They require review,
cannot override maintained skills by name, and must not contain credentials.

See [Professional Skill Library](../docs/guides/professional-skills.md) for the
catalog, loading behavior, commands and evidence sources.

<!-- BEGIN CHINESE TRANSLATION -->

---

<a id="chinese"></a>

# Liquid Agent Skills（中文）

这些技能包属于应用的功能性内容，保存在项目中，而不是数据盘上。`orchestration/` 负责用户意图管理和检测类型路由，`shared/` 包含可复用的科学分析方法，`assays/` 包含各类数据的专业指导。逻辑继承关系由各个 `SKILL.md` 中的 `metadata.parent` 声明。

本地学习得到的技能包默认保存在被 Git 忽略的 `user/` 中。它们需要经过审查，不能通过同名方式覆盖维护中的技能，也不能包含凭据。

有关目录、加载方式、命令和证据来源，请参阅[专业技能库](../docs/guides/professional-skills.md)。
