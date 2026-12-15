// 包括用户输入和历史在内，统一屏蔽常见联系信息及标记的敏感字段。
export function redact(text: string) {
  return text.replace(/(姓名|年龄|性别|籍贯|联系方式|电话|邮箱|手机号)[：:\s]*[^，,。；;\n]+/g, '$1 [已隐藏]')
    .replace(/[\w.+-]+@[\w.-]+|(?:\+?86[- ]?)?1[3-9](?:[- ]?\d){9}|0\d{2,3}[- ]?\d{7,8}|CONF-[\w-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+/gi, '[已隐藏]');
}

export function ChatMessage({ role, content }: { role: string; content: string }) {
  if (role !== 'user' && role !== 'assistant') return null;
  const user = role === 'user';
  return <div className={'agent-message ' + (user ? 'user' : 'agent')}>
    <strong>{user ? '你' : '招聘助手'}</strong>
    <span style={{ whiteSpace: 'pre-wrap' }}>{redact(content)}</span>
  </div>;
}
