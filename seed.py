"""为「先论空间」生成示例论文（中文 PDF + 元数据）。

用法（服务器上，在虚拟环境内）：
    WY_DATA_DIR=/home/liuyang/wenyuan/data venv/bin/python seed.py [--reset]

PDF 由本机 Chrome 无头打印生成，因此正文可被 pdftotext 抽取用于全文检索。
"""
from __future__ import annotations

import argparse
import hashlib
import html
import os
import random
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import app as wy

CHROME = os.environ.get("WY_CHROME", "/opt/google/chrome/chrome")
CST = timezone(timedelta(hours=8))

PAPERS = [
    {
        "title": "面向中文长文档的分层检索增强生成方法",
        "authors": "张若溪，陈嘉禾，刘彦",
        "affiliation": "清华大学计算机科学与技术系",
        "category": "cs.CL", "crosslist": "cs.AI",
        "keywords": "大语言模型，检索增强生成，长文本，中文信息处理",
        "comments": "16 页，6 图，4 表", "featured": 1, "days": 1,
        "abstract": (
            "检索增强生成（RAG）显著缓解了大语言模型的知识时效性与幻觉问题，但现有方法在处理数万字的中文长文档时，"
            "面临证据碎片化、检索粒度失配与上下文预算受限三重挑战。本文提出一种分层检索增强生成框架 HiRAG-CN："
            "首先以段落—章节两级结构对文档建索引，利用语义相似度与位置先验联合召回候选证据块；"
            "其次引入查询感知的证据压缩模块，在有限上下文预算下保留与问题相关的关键句；"
            "最后通过一致性校验解码抑制跨段落矛盾。在自建的中文技术报告问答数据集 CNLongQA（含 1 824 篇文档、"
            "9 350 个问题）上，本方法在答案准确率上较最强基线提升 6.8 个百分点，"
            "在证据覆盖率指标上提升 11.2%，并在长文档场景下将平均推理时延控制在 2.4 秒以内。"
            "消融实验表明，两级索引与证据压缩分别贡献了 4.1 与 3.6 个百分点的增益。"
        ),
        "sections": [
            ("1 引言", "中文科技文献与技术报告往往篇幅长、结构规范，但术语密度高、跨节引用频繁。"
                       "传统按固定窗口切分的检索方式容易把论证链条切断，使模型只能看到局部证据。"
                       "本文从索引结构、证据压缩与解码校验三个层面重新组织长文档问答流程。"),
            ("2 方法", "HiRAG-CN 由结构解析器、两级索引、查询改写器、证据压缩器与答案生成器组成。"
                       "结构解析器依据标题层级与编号规则恢复文档树；两级索引在段落与章节粒度上分别建立向量索引；"
                       "查询改写器将用户问题扩展为若干子查询，并对子查询分配不同的检索预算。"),
            ("3 实验", "我们在 CNLongQA 与两个公开中文长文本问答数据集上进行评测，采用精确匹配、"
                       "语义相似度与证据覆盖率三项指标。所有实验在单卡 A100 上完成，"
                       "基线包括稠密检索、重排序检索以及两种主流长上下文模型。"),
            ("4 结论", "实验结果表明，显式的文档结构与自适应的证据压缩对长文档问答同等重要。"
                       "后续工作将探索多模态文档中的图表证据检索，以及面向垂直领域的轻量化部署方案。"),
        ],
    },
    {
        "title": "基于扩散先验的低光照图像增强与去噪联合框架",
        "authors": "李明远，王思远，赵可",
        "affiliation": "上海交通大学电子信息与电气工程学院",
        "category": "cs.CV",
        "keywords": "扩散模型，低光照增强，图像去噪，联合优化",
        "comments": "13 页，8 图", "featured": 0, "days": 3,
        "abstract": (
            "低光照图像同时存在亮度不足、噪声放大与色彩偏移，分阶段的增强—去噪流程容易累积误差并产生块状伪影。"
            "本文提出一个基于扩散先验的联合框架，将亮度重建与噪声抑制统一到同一个反向扩散过程中："
            "在隐空间中对低光照图像施加可控的噪声重注入，并以配对的亮暗样本训练条件得分函数，"
            "使模型在恢复细节的同时抑制高频噪声。为缓解真实场景缺少配对数据的问题，"
            "我们设计了一种基于物理成像模型的退化解耦策略，从未配对数据中构造弱监督信号。"
            "在 LOL、SID 与自建的真实夜景数据集上，本方法在 PSNR、SSIM 与 LPIPS 三项指标上均优于现有方法，"
            "并在夜间行人检测的下游任务中将 mAP 提升 3.4 个百分点。"
        ),
        "sections": [
            ("1 引言", "夜间与室内弱光成像的信噪比极低，直接增强会同步放大噪声。"
                       "扩散模型的生成先验为同时处理两类退化提供了新的可能。"),
            ("2 相关工作", "传统方法依赖 Retinex 分解或直方图均衡，深度学习方法多采用监督式 U-Net 结构。"
                          "近年来，扩散模型在图像复原任务上展现出强大的先验建模能力。"),
            ("3 方法", "我们以预训练隐扩散模型为骨干，在隐空间设计亮度条件分支与噪声调度器，"
                       "并提出基于物理成像模型的弱监督构造流程，使模型可在未配对数据上训练。"),
            ("4 实验结果", "在三个数据集上的定量与定性对比表明，联合建模比两阶段方案在 PSNR 上平均高出 1.7 dB，"
                           "且显著减少色彩伪影。"),
        ],
    },
    {
        "title": "稀疏专家混合模型中的路由坍塌：诊断与缓解",
        "authors": "赵一鸣，周珂，钱牧",
        "affiliation": "北京大学信息科学技术学院",
        "category": "cs.LG", "crosslist": "cs.AI",
        "keywords": "专家混合，路由坍塌，训练稳定性，负载均衡",
        "comments": "18 页，7 图", "featured": 1, "days": 5,
        "abstract": (
            "稀疏专家混合（MoE）在相同算力预算下展现出优于稠密模型的语言建模能力，"
            "但训练过程常出现专家利用率高度不均衡的路由坍塌现象，导致有效参数量大幅缩水。"
            "本文从梯度流与路由分布两个角度给出坍塌的诊断指标，包括专家熵、路由置信度漂移与梯度贡献比，"
            "并在 1.3B 参数规模的模型上系统比较了四类缓解策略。实验发现："
            "辅助负载均衡损失能够延缓而不消除坍塌；容量因子调整只在训练早期有效；"
            "而所提出的「专家温度退火 + 路由噪声注入」组合策略可把专家熵从 0.31 提升至 0.78，"
            "在同等算力下将验证集困惑度降低 8.4%，且不增加推理开销。"
        ),
        "sections": [
            ("1 引言", "MoE 通过条件计算扩大参数规模，但路由器倾向于把 tokens 分配给少数专家，"
                       "形成自我强化的正反馈。本文关注如何在训练中保持健康的专家分工。"),
            ("2 诊断指标", "我们提出专家熵、路由置信度漂移与梯度贡献比三个指标，"
                          "分别从分布多样性、路由稳定性与优化信号分配的角度刻画坍塌程度。"),
            ("3 缓解策略", "系统比较负载均衡损失、容量因子调整、路由噪声注入与专家温度退火四类方法，"
                          "并给出可在常规训练脚本中低成本接入的组合方案。"),
            ("4 结论", "路由坍塌本质上是优化过程中的对称性破缺失衡，需要在训练全程持续干预。"
                       "组合策略在保持收敛速度的前提下显著改善专家利用率。"),
        ],
    },
    {
        "title": "非凸随机优化的方差缩减动量方法及其收敛性",
        "authors": "何静，吴天成",
        "affiliation": "复旦大学数学科学学院",
        "category": "math.OC", "crosslist": "cs.LG",
        "keywords": "随机优化，方差缩减，动量方法，非凸收敛性",
        "comments": "22 页", "featured": 0, "days": 8,
        "abstract": (
            "带方差缩减的随机梯度方法在非凸优化中取得了良好的理论性质，但动量与方差缩减的结合"
            "往往需要额外的存储或牺牲最优的常数项。本文提出一种单循环的方差缩减动量算法 VRSM，"
            "仅使用一份历史梯度快照即可同时获得动量的加速效应与方差缩减，"
            "并在仅有 L-光滑性假设下证明其达到 O(ε^{-3/2}) 的样本复杂度上界。"
            "在弱凸与非凸两类情形下，我们进一步给出了与动量系数相关的自适应步长选取规则。"
            "数值实验表明，在逻辑回归与小型神经网络训练任务上，VRSM 相比经典 SVRG 与 STORM 平均减少 27% 的梯度计算量。"
        ),
        "sections": [
            ("1 引言", "随机梯度下降的方差是限制收敛速度的主要因素之一。本文在单循环框架下统一处理动量与方差缩减。"),
            ("2 算法设计", "VRSM 在每次迭代中维护一个快照梯度，并用指数滑动平均更新方向估计，"
                          "通过自适应步长控制快照刷新频率。"),
            ("3 收敛性分析", "在标准假设下，我们给出期望梯度范数的收敛率，并讨论动量系数与步长的联合选择条件。"),
            ("4 数值实验", "在 UCI 数据集与小型卷积网络上，VRSM 在相同梯度预算下取得更低的训练损失。"),
        ],
    },
    {
        "title": "面向科研文献的知识图谱自动构建与推理",
        "authors": "孙澜，郑楷，程黎",
        "affiliation": "中国科学院自动化研究所",
        "category": "cs.AI", "crosslist": "cs.CL",
        "keywords": "知识图谱，信息抽取，学术文献，图推理",
        "comments": "15 页，5 图，3 表", "featured": 1, "days": 10,
        "abstract": (
            "学术文献蕴含丰富的实体与关系，但人工构建领域知识图谱成本高昂。"
            "本文提出一个端到端的学术知识图谱构建流水线 ScholarKG："
            "利用预训练语言模型完成术语识别、方法—数据集—指标三元组抽取与跨文献指代消解，"
            "并通过基于规则的约束校验抑制长尾错误。在 12 000 篇中文论文的语料上，"
            "三元组抽取的 F1 达到 78.6%，指代消解准确率达到 84.1%。"
            "基于构建的图谱，我们进一步实现了方法演进路径查询与跨领域方法迁移推荐两个应用，"
            "用户研究显示推荐结果的相关性评分为 4.2/5。"
        ),
        "sections": [
            ("1 引言", "科学知识图谱可支撑综述写作、选题分析与方法迁移。本文聚焦中文学术文献的自动化构建。"),
            ("2 流水线", "ScholarKG 包含抽取、消解、校验与融合四个阶段，各阶段均提供可替换的模型接口。"),
            ("3 应用", "基于图谱实现方法演进路径查询与跨领域迁移推荐，并构建了可交互的原型系统。"),
            ("4 讨论", "实验表明约束校验对长尾错误的抑制效果明显，但跨语言实体对齐仍是主要瓶颈。"),
        ],
    },
    {
        "title": "大模型辅助的单元测试生成：一项实证研究",
        "authors": "徐子涵，马潇",
        "affiliation": "浙江大学计算机科学与技术学院",
        "category": "cs.SE",
        "keywords": "软件测试，单元测试生成，大语言模型，实证研究",
        "comments": "12 页，4 图，6 表", "featured": 0, "days": 14,
        "abstract": (
            "大语言模型已被广泛用于自动生成单元测试，但生成的测试在覆盖率、可读性与可维护性之间的权衡尚缺乏系统评估。"
            "本文选取 6 个真实 Java 与 Python 项目，比较了 4 种提示策略与 3 种后处理过滤规则对测试质量的影响。"
            "实验表明：提供被测方法的调用上下文可将分支覆盖率提升 9.3 个百分点；"
            "基于变异测试的过滤规则能剔除 41% 的无效断言，但同时减少 12% 的有效测试；"
            "而在提示中加入项目测试风格示例，对可读性评分提升最为显著。"
            "我们据此总结出 5 条面向工程实践的提示与过滤建议。"
        ),
        "sections": [
            ("1 引言", "测试生成是提升软件质量的关键环节。本文关注提示工程与后处理对生成测试质量的联合影响。"),
            ("2 实验设计", "选取 6 个开源项目，构造 4 种提示策略与 3 种过滤规则的正交实验，"
                          "以覆盖率、变异杀死率与人工可读性评分作为指标。"),
            ("3 结果", "上下文提示带来最大覆盖率增益；变异过滤在提升断言有效性方面作用明显，但会损失部分测试。"),
            ("4 建议", "给出五条工程建议，包括提供调用上下文、注入风格示例以及以变异过滤作为二级筛选。"),
        ],
    },
    {
        "title": "面向 6G 的超大规模 MIMO 信道估计：张量分解视角",
        "authors": "罗嘉，邓一凡，韩珂",
        "affiliation": "东南大学信息科学与工程学院",
        "category": "eess.SP",
        "keywords": "超大规模 MIMO，信道估计，张量分解，6G",
        "comments": "14 页，7 图", "featured": 0, "days": 18,
        "abstract": (
            "超大规模 MIMO 的近场效应与空间非平稳性使传统基于稀疏性的信道估计方法性能下降。"
            "本文将宽带多天线信道张量化，提出一种低复杂度的秩自适应张量分解算法，"
            "在角度—时延—天线三个模态上联合利用低秩结构，并引入基于残差能量的秩估计准则。"
            "仿真结果显示，在 512 天线、400 MHz 带宽的设置下，所提方法相比正交匹配追踪类方法"
            "将归一化均方误差降低约 4.6 dB，同时把计算复杂度控制在其 1/5 以内。"
        ),
        "sections": [
            ("1 引言", "6G 系统将部署更大规模天线阵列，信道维度急剧增长，导频开销成为瓶颈。"),
            ("2 信道模型", "采用近场球面波与空间非平稳联合建模，将信道表示为三阶张量。"),
            ("3 算法", "提出秩自适应张量分解算法，通过交替最小二乘与残差能量准则实现低复杂度估计。"),
            ("4 仿真", "在多种移动速度与散射环境下验证算法性能与复杂度。"),
        ],
    },
    {
        "title": "单细胞转录组数据的批次效应校正基准评测",
        "authors": "林溪，唐宇",
        "affiliation": "复旦大学生命科学学院",
        "category": "q-bio",
        "keywords": "单细胞测序，批次效应，基准评测，生物信息学",
        "comments": "20 页，9 图", "featured": 0, "days": 22,
        "abstract": (
            "批次效应校正方法众多，但在保留真实生物异质性与消除技术偏差之间的平衡缺乏统一评测。"
            "本文构建了一个覆盖 9 个数据集、3 种批次结构的评测基准，"
            "从批次混合度、生物信号保留度与下游聚类一致性三个维度评估 11 种主流方法。"
            "结果显示：没有任何方法在所有维度上占优；基于图嵌入的方法在批次混合度上表现最佳，"
            "但对稀有细胞类型的过校正风险最高。我们进一步给出按数据类型与批次结构选择方法的决策树。"
        ),
        "sections": [
            ("1 引言", "单细胞数据整合是下游分析的前提，方法选择直接影响生物学结论。"),
            ("2 基准设计", "构建 9 个数据集与三类批次结构，定义混合度、信号保留与聚类一致性指标。"),
            ("3 结果", "系统性比较 11 种方法，给出各方法在不同场景下的优劣与风险提示。"),
            ("4 建议", "提供决策树与可复现的实验脚本，帮助研究者在实际项目中作出选择。"),
        ],
    },
    {
        "title": "数字化转型对企业全要素生产率的影响：基于中国上市公司的证据",
        "authors": "王谦，李舒",
        "affiliation": "中国人民大学经济学院",
        "category": "econ",
        "keywords": "数字经济，全要素生产率，数字化转型，面板数据",
        "comments": "17 页，5 表", "featured": 0, "days": 26,
        "abstract": (
            "本文基于 2010—2024 年中国 A 股上市公司样本，利用文本分析构建企业数字化转型指数，"
            "并采用双向固定效应与工具变量法识别其对企业全要素生产率的影响。"
            "研究发现：数字化转型指数每提高一个标准差，企业全要素生产率平均提升 3.1%；"
            "该效应在制造业与中小企业中更为显著，且主要通过降低库存周转天数与提高研发效率两条渠道实现。"
            "进一步分析表明，数字化投入存在明显的门槛效应，只有在组织流程同步调整的企业中才转化为生产率提升。"
        ),
        "sections": [
            ("1 引言", "数字化转型是否能真正转化为生产率，是政策与学界共同关注的问题。"),
            ("2 数据与变量", "基于年报文本构建数字化指数，使用 LP 方法估计全要素生产率。"),
            ("3 实证结果", "基准回归显示显著正向效应，工具变量与稳健性检验支持主要结论。"),
            ("4 政策含义", "组织变革需与数字化投入同步推进，避免只重技术投入的「伪转型」。"),
        ],
    },
    {
        "title": "基于多中心数据的新冠重症预警模型外部验证",
        "authors": "陈默，黄欣，周航",
        "affiliation": "中山大学附属第一医院",
        "category": "med",
        "keywords": "临床预测模型，外部验证，重症预警，多中心研究",
        "comments": "11 页，4 图，3 表", "featured": 0, "days": 31,
        "abstract": (
            "已有新冠重症预警模型多在单中心数据上开发，外部泛化能力不足。"
            "本研究纳入 5 家医院共 3 862 例住院患者，对 3 个公开模型进行外部验证，"
            "并基于可解释的梯度提升树重新训练模型。结果显示，原始模型在外部数据上的 AUC 从 0.86 降至 0.71—0.76，"
            "校准曲线明显偏离；重新训练后的模型在保留 0.83 AUC 的同时显著改善了校准度（Brier 分数降低 0.06）。"
            "年龄、血氧饱和度、淋巴细胞计数与 C 反应蛋白是跨中心稳定的预测因子。"
        ),
        "sections": [
            ("1 引言", "预测模型的外部验证是临床落地前的必要步骤。"),
            ("2 方法", "纳入 5 家医院住院患者，比较 3 个公开模型与重新训练模型的表现。"),
            ("3 结果", "原始模型泛化性能下降明显，重训练模型在区分度与校准度上均更优。"),
            ("4 讨论", "跨中心稳定因子可作为精简版评分表的候选变量。"),
        ],
    },
]


def build_html(p: dict) -> str:
    authors = "，".join(wy.split_authors(p["authors"]))
    filler = [
        "本节进一步说明研究设计与实现细节。为保证结论的可靠性，我们在数据划分、超参数选择与评价指标上"
        "采用统一设置，并对多次独立运行的结果取平均。所有对比方法均在相同硬件条件下复现。",
        "需要指出的是，上述分析依赖若干建模假设。当这些假设不成立时，结论可能发生变化，"
        "这也是后续工作的一个方向。补充实验、实现细节与误差分析见附录。",
    ]
    blocks = []
    for heading, paras in p["sections"]:
        if not isinstance(paras, (list, tuple)):
            paras = [paras]
        body = "".join(f"<p>{html.escape(t)}</p>" for t in list(paras) + filler)
        blocks.append(f"<h2>{html.escape(heading)}</h2>{body}")
    sections = "\n".join(blocks)
    refs = "".join(
        f"<p class='ref'>[{i}] 示例参考文献 {i}，作者. 题目. 期刊, 2023, 12(3): 45-67.</p>"
        for i in range(1, 9)
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>{html.escape(p['title'])}</title>
<style>
  @page {{ size: A4; margin: 22mm 20mm; }}
  body {{ font-family: "Noto Serif CJK SC", "Noto Serif SC", serif; font-size: 11.5pt; line-height: 1.9; color: #111; }}
  h1 {{ font-size: 19pt; text-align: center; margin: 0 0 14px; line-height: 1.5; }}
  .authors {{ text-align: center; font-size: 12pt; margin-bottom: 4px; }}
  .affil {{ text-align: center; font-size: 10pt; color: #444; margin-bottom: 20px; }}
  h2 {{ font-size: 12.5pt; margin: 20px 0 8px; }}
  .abstract {{ background: #f6f4ef; border-left: 3px solid #a4161a; padding: 12px 16px; font-size: 10.8pt; }}
  .kw {{ font-size: 10.5pt; color: #333; margin-top: 8px; }}
  .ref {{ font-size: 10pt; margin: 4px 0; }}
  .head {{ text-align: center; font-size: 9.5pt; color: #777; margin-bottom: 18px; }}
  p {{ text-align: justify; text-indent: 2em; margin: 6px 0; }}
  .abstract p, .ref {{ text-indent: 0; }}
</style></head>
<body>
  <div class="head">先论空间 · XianLun Preprints · {p['category']}</div>
  <h1>{html.escape(p['title'])}</h1>
  <div class="authors">{html.escape(authors)}</div>
  <div class="affil">{html.escape(p['affiliation'])}</div>
  <div class="abstract"><strong>摘要：</strong>{html.escape(p['abstract'])}
    <div class="kw"><strong>关键词：</strong>{html.escape(p['keywords'])}</div>
  </div>
  {sections}
  <h2>参考文献</h2>
  {refs}
</body></html>"""



def make_pdf(p: dict, workdir: Path) -> Path:
    html_path = workdir / "paper.html"
    pdf_path = workdir / "paper.pdf"
    html_path.write_text(build_html(p), encoding="utf-8")
    cmd = [
        CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
        f"--user-data-dir={workdir / 'profile'}",
        "--no-pdf-header-footer", "--virtual-time-budget=4000",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=240)
    if not pdf_path.exists() or pdf_path.stat().st_size < 2000:
        raise RuntimeError(
            "Chrome 生成 PDF 失败：" + proc.stderr.decode("utf-8", "replace")[-800:]
        )
    return pdf_path


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="清空现有 papers 后重新生成")
    args = parser.parse_args()

    wy.init_db()
    wy.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    db = sqlite3.connect(wy.DB_PATH)
    db.row_factory = sqlite3.Row
    if args.reset:
        for row in db.execute("SELECT pdf_path FROM papers").fetchall():
            if row["pdf_path"]:
                (wy.UPLOAD_DIR / row["pdf_path"]).unlink(missing_ok=True)
        db.execute("DELETE FROM papers")
        db.commit()
        print("已清空 papers 表")

    rng = random.Random(2035)
    created = 0
    for p in PAPERS:
        exists = db.execute("SELECT 1 FROM papers WHERE title = ?", (p["title"],)).fetchone()
        if exists:
            print("跳过（已存在）：", p["title"])
            continue

        with tempfile.TemporaryDirectory(prefix="wy_seed_") as tmp:
            workdir = Path(tmp)
            pdf = make_pdf(p, workdir)
            identifier = wy.next_identifier(db)
            target = wy.UPLOAD_DIR / f"{identifier}.pdf"
            shutil.copyfile(pdf, target)
            size = target.stat().st_size
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            pages, fulltext = wy.probe_pdf(target)

        when = datetime.now(CST) - timedelta(days=p["days"], hours=rng.randint(0, 20))
        iso = when.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        db.execute(
            "INSERT INTO papers(identifier,title,authors,affiliation,abstract,category,crosslist,"
            "keywords,comments,license,submitter_name,submitter_email,pdf_path,pdf_size,pdf_sha256,"
            "page_count,fulltext,status,featured,views,downloads,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'published',?,?,?,?,?)",
            (identifier, p["title"], p["authors"], p["affiliation"], p["abstract"], p["category"],
             p.get("crosslist", ""), p["keywords"], "", "CC BY 4.0", "平台示例数据",
             "seed@wenyuan.example", f"{identifier}.pdf", size, digest, pages, fulltext,
             p["featured"], rng.randint(180, 1600), rng.randint(40, 420), iso, iso),
        )
        db.commit()
        created += 1
        print(f"  已生成 {identifier} · {pages} 页 · {size / 1024:.0f} KB · {p['title']}")

    total = db.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    db.close()
    print(f"完成：新增 {created} 篇，当前共 {total} 篇。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

