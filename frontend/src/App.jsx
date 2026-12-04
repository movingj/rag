import React from 'react';
import { Layout, Tabs, Typography } from 'antd';
import ChatPage from './components/ChatPage.jsx';
import RetrievePage from './components/RetrievePage.jsx';
import DocsPage from './components/DocsPage.jsx';

const { Header, Content } = Layout;
const { Title } = Typography;

export default function App() {
  const items = [
    { key: 'chat', label: '智能问答', children: <ChatPage /> },
    { key: 'retrieve', label: '检索测试', children: <RetrievePage /> },
    { key: 'docs', label: '文档管理', children: <DocsPage /> },
  ];

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Header style={{ background: '#fff', borderBottom: '1px solid #f0f0f0', padding: '0 24px' }}>
        <Title level={4} style={{ margin: 0, lineHeight: '64px' }}>RAG 知识库演示</Title>
      </Header>
      <Content style={{ maxWidth: 1000, width: '100%', margin: '0 auto', padding: 24 }}>
        <Tabs items={items} />
      </Content>
    </Layout>
  );
}
