// 仅用于展示，不能替代服务端的结构化脱敏或修改请求参数。
const mask = '[已隐藏]';
const surnames = '赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜谢邹喻柏水窦章云苏潘葛范彭郎鲁韦马苗方俞任袁柳唐罗薛伍余米贝姚孟顾尹江钟高林徐夏蔡田胡杜刘梁宋黄董程邓肖叶卢贾曾陈周邱谭陆汪丁熊白廖石段侯邵毛邢龙靳';
// 用招聘称谓、联系动作、所属关系或人口属性提供姓名证据。普通短词不因首字是姓氏而被遮盖。
const family = '(?:欧阳|司马|上官|[' + surnames + '])';
const name = family + '[\\u4e00-\\u9fff]{1,2}';
const title = '候选人|应聘者|面试者|求职者|联系人|面试官|请联系|联系|通知|邀请|推荐|我是|我叫|叫做';
const boundary = '[\\s，,、；;：:。.!！?？|（）()【】「」“”‘’"\\x27]';
const relation = '的(?:简历|面试|筛选|复核|应聘|工作|学历|项目|资料|记录|结果|排名|详情|联系方式)';
const attribute = '先生|女士|[男女]|\\d{1,2}岁|毕业|今年|来自|应聘|擅长|有\\d';
const titled = new RegExp('((?:' + title + ')' + boundary + '{0,5})(' + name +
  ')(?=$|' + boundary + '|的|并|进行|参加|安排|' + attribute + ')', 'gu');
const described = new RegExp('(^|' + boundary + '|关于|查看|查阅|核对|安排|查询|跟进|与|给|为)(' + name +
  ')(?=' + boundary + '{0,5}(?:' + relation + '|' + attribute + '|联系方式|电话|邮箱|手机号|籍贯|年龄|性别))', 'gu');
const nameOnly = new RegExp('^(' + boundary + '{0,4})(' + name + ')(?=' + boundary + '{0,4}$)', 'u');
const labelled = /(姓名[ \t]{0,4}(?:为|是|[:：=])?[ \t]{0,4})[\u4e00-\u9fff](?:[ \t　]{0,4}[\u4e00-\u9fff]){1,3}(?=$|[\s，,。；;|、（）()])/gu;
function hideName(whole: string, prefix: string, word: string) {
  // 任职、任务及技术能力词即使出现在“候选人”之后也不是姓名。
  return /^(?:任[务职]|高[并可性级效质]|程序员|工程师)/.test(word) ? whole : prefix + mask;
}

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
    .replace(labelled, '$1' + mask)
    .replace(/(姓名|年龄|性别|籍贯|户籍|联系方式|电话|邮箱|手机号|身份证号?)\s*(?:为|是|[:：=])?\s*[^，,。；;|\s]+/g, '$1' + mask)
    .replace(/(?:来自|籍贯为?|户籍在?)[\u4e00-\u9fff]{2,10}(?=[，,。；;|\s]|$)/g, mask)
    .replace(nameOnly, hideName)
    .replace(titled, hideName)
    .replace(described, hideName)
    .replace(/(?:男|女)性?[\s,，、|/]+(?:1[0-9]|[2-9]\d)(?:周?岁)?(?=$|[\s,，。；;|/])/g, mask)
    .replace(/(?:男|女)性?(?=$|[，,、。；;|\s/）)]|\d|生)|(?<!\d)\d{1,3}\s*周?岁|[\u4e00-\u9fff]{2,6}(?:省|市|县)?人(?=[，,、。；;|\s]|$)/g,
      part => part.endsWith('人') && /候选人|负责人|联系人|招聘人/.test(part) ? part : mask);
}
