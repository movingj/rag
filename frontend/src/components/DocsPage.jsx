import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Popconfirm, Radio, Space, Table, Tag, Upload, message } from 'antd';
import { InboxOutlined } from '@ant-design/icons';
import { api } from '../api.js';

const { Dragger } = Upload;

export default function DocsPage() {
  const [rows, setRows] = useState([]);
  const [asyncMode, setAsyncMode] = useState(false);
  const [stats, setStats] = useState({ documents: 0, chunks: 0, ocr: false });

  const refresh = useCallback(async () => {
    try {
      const [docs, s] = await Promise.all([api.documents(), api.stats()]);
      setRows(docs.documents || []);
      setStats(s);
    } catch (e) {
      message.error(e.message);
    }
  }, []);

  // 用 ref 保存最新 rows，避免把它放进 effect 依赖导致轮询自我重启
  const rowsRef = useRef(rows);
  useEffect(() => {
    rowsRef.current = rows;
  }, [rows]);

  useEffect(() => {
    refresh();
    const timer = setInterval(() => {
      const hasActive = rowsRef.current.some((r) =>
        ['pending', 'processing', 'embedding'].includes(r.status),
      );
      if (hasActive) refresh();
    }, 2000);
    return () => clearInterval(timer);
  }, [refresh]);

  const upload = async (file) => {
    try {
      const data = await api.ingestFile(file, asyncMode);
      message.success(asyncMode ? `任务已提交：${data.task_id}` : `导入完成：${data.chunks} 个分块`);
      refresh();
    } catch (e) {
      message.error(e.message);
    }
    return false;
  };

  const remove = async (id) => {
    try {
      await api.deleteDocument(id);
      message.success('已删除');
      refresh();
    } catch (e) {
      message.error(e.message);
    }
  };

  const columns = [
    { title: '文件名', dataIndex: 'filename', key: 'filename' },
    {
      title: '状态', dataIndex: 'status', key: 'status', width: 120,
      render: (status) => <Tag color={status === 'ready' ? 'green' : status === 'failed' ? 'red' : 'blue'}>{status}</Tag>,
    },
    { title: '进度', dataIndex: 'progress', key: 'progress', width: 90, render: (v) => `${v}%` },
    { title: '大小', dataIndex: 'size', key: 'size', width: 100, render: (v) => `${Math.round(v / 1024)} KB` },
    {
      title: '操作', key: 'action', width: 100,
      render: (_, r) => (
        <Popconfirm title="确认删除？" onConfirm={() => remove(r.id)}>
          <Button size="small" danger>删除</Button>
        </Popconfirm>
      ),
    },
  ];

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="middle">
      <Radio.Group value={asyncMode} onChange={(e) => setAsyncMode(e.target.value)}>
        <Radio.Button value={false}>同步导入</Radio.Button>
        <Radio.Button value={true}>异步导入</Radio.Button>
      </Radio.Group>
      <Dragger accept=".pdf,.docx,.txt,.md" showUploadList={false} beforeUpload={upload}>
        <p className="ant-upload-drag-icon"><InboxOutlined /></p>
        <p className="ant-upload-text">点击或拖拽文件到此处上传</p>
        <p className="ant-upload-hint">支持 PDF / DOCX / TXT / MD，单个文件不超过 4MB</p>
      </Dragger>
      <Table rowKey="id" columns={columns} dataSource={rows} pagination={false} />
      <Button onClick={refresh}>刷新</Button>
      <span>文档 {stats.documents} 个 · 分块 {stats.chunks} 个 · OCR {stats.ocr ? '可用' : '不可用'}</span>
    </Space>
  );
}
