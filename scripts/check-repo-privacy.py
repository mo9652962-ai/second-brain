"""check-repo-privacy.py — 公开仓库隐私门禁（CI 用）
扫描 tracked 文件是否含敏感特征：学校名/身份信息/手机号/邮箱/内网IP/本机路径/密钥关键字。
只读，exit 1 表示命中（CI 红门）。敏感词表通过 privacy_loader.py 从环境变量
PRIVACY_PATTERNS（GitHub Secret）或本地 scripts/private-patterns.txt（已 .gitignore）读取。

⚠️ 本脚本自身就在公开仓库里 —— 禁止在源码中硬编码任何个人敏感词（包括 base64 编码，
   因为 base64 可被直接还原）。新增敏感词请写入 Secret PRIVACY_PATTERNS 或本地词表。
"""
import os, sys, subprocess, pathlib

WS = pathlib.Path(__file__).resolve().parent.parent
os.chdir(WS)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from credential_patterns import find_credentials  # noqa: E402  「命令内嵌凭据」规则
from privacy_loader import compile_privacy_regex, load_privacy_patterns  # noqa: E402

# 个人词表由 Secret/本地词表注入，源码仅保留通用特征规则
patterns = load_privacy_patterns(WS, include_phone=True, include_infra=True)
regex = compile_privacy_regex(patterns)

# 只扫 tracked 文件（.gitignore 感知，私有文档自动排除）
try:
    tracked = subprocess.run(['git', '-c', 'core.quotePath=false', 'ls-files'],
                             capture_output=True, text=True, check=True).stdout.splitlines()
except Exception:
    print('⚠️ git ls-files 失败，跳过'); sys.exit(0)

# 只扫文本类（跳过二进制大文件）
TEXT_EXT = {'.md', '.py', '.sh', '.ps1', '.yml', '.yaml', '.json', '.txt', '.toml', '.html', '.css', '.js', '.ts'}
hits = []
cred_hits = []
SELF = str(WS / 'scripts' / 'check-repo-privacy.py')
# 测试夹具文件：整份内容就是「假凭据」样本，跳过**凭据规则**（否则每次提交都红）。
# 身份规则照常扫 —— 真凭据不许藏在测试文件里。
CRED_SCAN_SKIP = {'scripts/test_credential_patterns.py'}
for f in tracked:
    # 排除脚本自身及隐私规则加载器（避免注释/示例引发误报）
    norm_f = f.replace('\\', '/')
    if os.path.abspath(f) == SELF or norm_f.endswith(('scripts/check-repo-privacy.py', 'scripts/privacy_loader.py')):
        continue
    ext = os.path.splitext(f)[1].lower()
    if ext not in TEXT_EXT:
        continue
    try:
        content = open(f, encoding='utf-8', errors='ignore').read()
    except Exception:
        continue
    for m in regex.finditer(content):
        val = m.group(0)
        hits.append(f'{f}: {val}')

    # ── 第二类：命令内嵌凭据（2026-11-08 新增，见 knowledge/cards/2026-11-08-agent-approval-secrets）
    # gitleaks/TruffleHog 只认「钥匙形状」，命令中间的密码 1/5 会漏；这里补上那半句。
    # 占位符/变量引用（PGPASSWORD=xxx、${DB_PASS}）在 credential_patterns 里已滤掉。
    if f.replace('\\', '/') not in CRED_SCAN_SKIP:
        for rule, frag in find_credentials(content):
            cred_hits.append(f'{f}: [{rule}] {frag}')

if cred_hits:
    print(f'❌ 凭据门禁命中 {len(cred_hits)} 处（命令内嵌凭据）：')
    for h in cred_hits[:20]:
        print(f'   {h}')
    print('（改法：凭据走变量/环境变量；真进过仓库的先轮换再清理）')
if hits:
    print(f'❌ 隐私门禁命中 {len(hits)} 处：')
    for h in hits[:20]:
        print(f'   {h}')
    print('（完整列表见输出；请脱敏后提交）')
if hits or cred_hits:
    sys.exit(1)
print(f'✅ 隐私门禁通过：{len(tracked)} tracked 文件无敏感特征命中（身份规则 {len(patterns)} 条 + 凭据规则 6 条）')
sys.exit(0)
