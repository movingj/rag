"""演示用文档。smoke_test 和 seed_demo 共用。"""

DOC_A = """# FastGPT 简介

FastGPT 是一个基于大语言模型的知识库问答平台，由 Labring 团队开源。
它提供了数据导入、RAG 检索、可视化工作流编排等开箱即用的能力，
让开发者无需大量配置即可搭建复杂的问答系统。

## 三层数据结构

FastGPT 的知识库采用三层结构：Dataset（知识库）、Collection（集合）、Data（数据块）。
Dataset 是最上层的隔离单位，一个 Dataset 下可以挂多个 Collection，
每个 Collection 在导入时会被切分成若干 Data 块并向量化入库。

## 检索方式

FastGPT 支持三种检索模式：向量检索（embedding）、全文检索（fullTextRecall）、
混合检索（mixedRecall）。混合检索会同时走向量与全文两路，再用 RRF 融合排序。
"""

DOC_B = """# RAG 的基本原理

RAG（Retrieval-Augmented Generation，检索增强生成）把「检索」和「生成」两个阶段结合起来。

第一阶段是索引：把文档切分成块（chunk），用 embedding 模型转成向量，存入向量数据库。
第二阶段是检索：把用户问题也转成向量，在向量库里做相似度搜索，取回最相关的若干块。
第三阶段是生成：把检索到的块拼进 Prompt 的上下文，让大模型基于这些材料作答。

## 为什么要切分

切分是为了让每个向量只承载一个相对独立的语义单元。块太大，向量会被稀释，
检索精度下降；块太小，上下文不完整，模型容易答非所问。常见做法是
按 500 字左右切分，并在相邻块之间保留 80 字左右的重叠。
"""

DOC_C = """# pgvector 简介

pgvector 是 PostgreSQL 的向量检索扩展，提供 vector 类型和多种距离算子。
它把向量直接存进普通表里，因此可以和业务数据做 JOIN，不需要额外维护一套向量数据库。

## 距离算子

pgvector 提供三个距离算子：<-> 是欧氏距离，<#> 是负内积，<=> 是余弦距离。
做文本语义检索时通常用余弦距离，配合 vector_cosine_ops 建 HNSW 索引。

## 索引类型

pgvector 支持 IVFFlat 和 HNSW 两种索引。IVFFlat 建索引快、内存占用小，
但需要预先聚类；HNSW 查询更快、召回更高，代价是建索引更慢、占用更多内存。
数据量在百万级以内时，HNSW 通常是更好的选择。
"""

DOCS = [
    ("FastGPT架构.md", DOC_A),
    ("RAG原理.md", DOC_B),
    ("pgvector简介.md", DOC_C),
]
