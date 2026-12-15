// 仅用于展示，不能替代服务端的结构化脱敏或修改请求参数。
const mask = '[已隐藏]';
const surnames = '赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜谢邹喻柏水窦章云苏潘葛范彭郎鲁韦马苗方俞任袁柳唐罗薛伍余米贝姚孟顾尹江钟高林徐夏蔡田胡杜刘梁宋黄董程邓肖叶卢贾曾陈周邱谭陆汪丁熊白廖石段侯邵毛邢龙靳';
const name = '(?:欧阳|司马|上官|[' + surnames + '])[\\u4e00-\\u9fff]{1,2}';
const person = new RegExp('(^|[\\s，,、；;：:。|（(]|候选人|应聘者|我是|我叫|叫做|推荐|联系人)(' + name +
  ')(?=$|[\\s，,、；;：:。|）)]|先生|女士|[男女]|\\d{1,2}岁|毕业|今年|来自|应聘|擅长|有\\d)', 'gu');

export function redact(input: unknown): string {
  if (typeof input !== 'string') return '';
  if (/(?:<\s*(?:think|analysis|reasoning)\b|思维链|内部推理|推理过程|思考过程|chain.of.thought|reasoning_content|traceback|stack trace|(?:^|\n)\s*at\s+\w+\.|^\s*[\[{]["'{])/i.test(input)) {
    return '内容包含内部信息，已隐藏';
  }
  return input.replace(/[\u200b-\u200f\ufeff]/g, '')
    .replace(/[０-９]/g, d => String.fromCharCode(d.charCodeAt(0) - 65248))
    .replace(/(?:api[ _-]?key|access[_-]?token|refresh[_-]?token|authorization|密钥|口令|密码|secret|Bearer|token)\s*["']?\s*[:：=]?\s*["']?(?:Bearer\s+)?[a-z0-9_.+/=-]+/gi, mask)
    .replace(/\b(?:CONF-|sk[-_]|pk_live_|gh[pousr]_|github_pat_|AKIA|AIza)[a-z0-9_-]+|eyJ[\w-]*\.[\w-]+\.[\w-]+/gi, mask)
    .replace(/[\w.%+-]{1,64}@[\w.-]{1,255}\.[a-z]{2,}/gi, mask)
    .replace(/(?:JOB|TASK|CAND|BATCH|EVID)-[a-z0-9_-]+|(?<!\d)\d{6}[ -]?\d{8}[ -]?\d{3}[\dXx](?!\d)|(?<!\d)\d{15}(?!\d)|(?:\+?86[\s().-]*)?1[\s.·/\\_()（）—–－、，,|:：-]*[3-9](?:[\s.·/\\_()（）—–－、，,|:：-]*\d){9}|0\d{2,3}[- ]?\d{7,8}/gi,
      part => /^(JOB|TASK|CAND|BATCH|EVID)-/i.test(part) ? part : mask)
    .replace(/(姓名|年龄|性别|籍贯|户籍|联系方式|电话|邮箱|手机号|身份证号?)\s*(?:为|是|[:：=])?\s*[^，,。；;|\s]+/g, '$1' + mask)
    .replace(/(?:来自|籍贯为?|户籍在?)[\u4e00-\u9fff]{2,10}(?=[，,。；;|\s]|$)/g, mask)
    .replace(person, (whole, prefix, word) => /^(项目|高并发|高可用|高性能|高级|高学历|高质量|高效率|数据库|程序员|开发|工作|工程师)/.test(word) ? whole : prefix + mask)
    .replace(/(?:男|女)性?[\s,，、|/]+(?:1[0-9]|[2-9]\d)(?:周?岁)?(?=$|[\s,，。；;|/])/g, mask)
    .replace(/(?:男|女)性?(?=$|[，,、。；;|\s/）)]|\d|生)|(?<!\d)\d{1,3}\s*周?岁|[\u4e00-\u9fff]{2,6}(?:省|市|县)?人(?=[，,、。；;|\s]|$)/g,
      part => part.endsWith('人') && /候选人|负责人|联系人|招聘人/.test(part) ? part : mask);
}
