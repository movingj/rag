import React, { useState } from 'react';
import { Button, Card, Input, InputNumber, List, Space, Spin, Typography, message } from 'antd';
import { api } from '../api.js';

const { TextArea } = Input;
const { Text, Paragraph } = Typography;

export default function ChatPage() {
  const [question, setQuestion] = useState('');
  const [topK, setTopK] = useState(3);
  const [answer, setAnswer] = useState('');
  const [sources, setSources] = useState([]);
  const [loading, setLoading] = useState(false);

  const ask = async () => {
    if (!question.trim()) return;
    setLoading(true);
    try {
      const data = await api.query(question, topK);
      setAnswer(data.answer);
      setSources(data.sources || []);
    } catch (e) {
      message.error(e.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="middle">
      <TextArea
        rows={3}
        value={question}
        onChange={(e) => setQuestion(e.target.value)}
        placeholder="输入问题，例如：文档中关于网络配置是怎么说的？"
      />
      <Space>
        <InputNumber min={1} max={10} value={topK} onChange={setTopK} style={{ width: 100 }} />
        <Button type="primary" onClick={ask} loading={loading}>提问</Button>
      </Space>
      <Spin spinning={loading}>
        <Card title="回答">
          <Paragraph>{answer || '暂无回答'}</Paragraph>
        </Card>
      </Spin>
      {sources.length > 0 && (
        <Card title={`来源（${sources.length}）`} size="small">
          <List
            dataSource={sources}
            renderItem={(s, i) => (
              <List.Item key={s.id}>
                <Text type="secondary">[{i + 1}] {s.document_id} · {s.score}</Text>
                <Paragraph ellipsis={{ rows: 2 }} style={{ margin: 0 }}>{s.text}</Paragraph>
              </List.Item>
            )}
          />
        </Card>
      )}
    </Space>
  );
}
