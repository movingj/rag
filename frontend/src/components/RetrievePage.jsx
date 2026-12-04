import React, { useState } from 'react';
import { Button, Input, Space, Table, message } from 'antd';
import { api } from '../api.js';

export default function RetrievePage() {
  const [q, setQ] = useState('');
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(false);

  const search = async () => {
    if (!q.trim()) return;
    setLoading(true);
    try {
      const data = await api.retrieve(q, 5);
      setRows(data.hits || []);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  const columns = [
    { title: '分数', dataIndex: 'score', key: 'score', width: 100, render: (v) => Number(v).toFixed(4) },
    { title: '文档', dataIndex: 'document_id', key: 'document_id', width: 180 },
    { title: '内容', dataIndex: 'text', key: 'text', ellipsis: true },
  ];

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="middle">
      <Space.Compact style={{ width: '100%' }}>
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="输入检索词" onPressEnter={search} />
        <Button type="primary" onClick={search} loading={loading}>检索</Button>
      </Space.Compact>
      <Table rowKey="id" columns={columns} dataSource={rows} loading={loading} pagination={false} />
    </Space>
  );
}
