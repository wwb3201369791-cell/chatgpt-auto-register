"""
ChatGPT 批量注册 - 重构版 (简化测试版)

特点：
- 模块化设计
- 无硬编码隐私数据（需用户自行配置 .env）
- 异步优化
- 更好的错误处理

使用方法：
1. 复制 .env.example 为 .env
2. 在 .env 中填入你的临时邮箱 API 配置
3. 运行: python run_register.py -n 1
"""

import asyncio
import os
import sys
import time
import random
import string
import re
import csv
import logging
from datetime import datetime
from typing import Optional, Dict, List
from dataclasses import dataclass, field

# 尝试加载 dotenv
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import nodriver as uc

# ============ 日志配置 ============
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger("chatgpt_register")


# ============ 配置类 ============
@dataclass
class Config:
    """注册配置 - 从环境变量加载"""
    
    # 邮箱服务（必须由用户配置）
    temp_email_api: str = field(default_factory=lambda: os.getenv("TEMP_EMAIL_API", ""))
    admin_password: str = field(default_factory=lambda: os.getenv("ADMIN_PASSWORD", ""))
    
    # 注册配置
    batch_count: int = field(default_factory=lambda: int(os.getenv("BATCH_COUNT", "1")))
    headless: bool = field(default_factory=lambda: os.getenv("HEADLESS", "false").lower() == "true")
    max_retries: int = field(default_factory=lambda: int(os.getenv("MAX_RETRIES", "3")))
    retry_delay: int = field(default_factory=lambda: int(os.getenv("RETRY_DELAY", "5")))
    
    # 输出
    output_file: str = field(default_factory=lambda: os.getenv("OUTPUT_FILE", "registered_accounts.csv"))
    
    def validate(self) -> bool:
        """验证必要配置是否存在"""
        if not self.temp_email_api or self.temp_email_api == "https://your-email-api.example.com":
            logger.error("❌ 请在 .env 文件中配置 TEMP_EMAIL_API")
            return False
        if not self.admin_password or self.admin_password == "your_admin_password_here":
            logger.error("❌ 请在 .env 文件中配置 ADMIN_PASSWORD")
            return False
        return True


# ============ 自定义异常 ============
class RegistrationError(Exception):
    """注册基础异常"""
    pass

class EmailCreationError(RegistrationError):
    """邮箱创建失败"""
    pass

class VerificationCodeTimeout(RegistrationError):
    """验证码获取超时"""
    pass

class BrowserStepError(RegistrationError):
    """浏览器操作步骤失败"""
    def __init__(self, step: str, message: str):
        self.step = step
        super().__init__(f"步骤 '{step}' 失败: {message}")


# ============ 结果数据类 ============
@dataclass
class RegistrationResult:
    """注册结果"""
    success: bool = False
    email: Optional[str] = None
    password: Optional[str] = None
    error: Optional[str] = None
    elapsed_time: float = 0.0
    failed_step: Optional[str] = None


# ============ 临时邮箱服务 ============
class TempEmailService:
    """临时邮箱服务（异步）"""
    
    def __init__(self, config: Config):
        self.api_url = config.temp_email_api
        self.admin_password = config.admin_password
    
    async def create_email(self) -> Dict:
        """创建临时邮箱"""
        import aiohttp
        
        name = 'chatgpt_' + ''.join(random.choices(string.ascii_lowercase + string.digits, k=8))
        
        try:
            async with aiohttp.ClientSession() as session:
                headers = {
                    'User-Agent': 'Mozilla/5.0',
                    'Content-Type': 'application/json',
                    'x-admin-auth': self.admin_password
                }
                
                async with session.post(
                    f"{self.api_url}/admin/new_address",
                    headers=headers,
                    json={"name": name},
                    timeout=aiohttp.ClientTimeout(total=10)
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return {"address": data.get('address'), "jwt": data.get('jwt')}
                    else:
                        raise EmailCreationError(f"API返回状态码: {resp.status}")
        except Exception as e:
            raise EmailCreationError(f"创建邮箱失败: {e}")
    
    async def get_verification_code(self, jwt_token: str, max_tries: int = 25) -> str:
        """获取验证码（异步轮询）"""
        import aiohttp
        
        headers = {"Authorization": f"Bearer {jwt_token}"}
        patterns = [
            r'code is:?\s*(\d{6})',
            r'验证码[是为：:\s]*(\d{6})',
            r'\b(\d{6})\b'
        ]
        
        async with aiohttp.ClientSession() as session:
            for i in range(max_tries):
                try:
                    async with session.get(
                        f"{self.api_url}/api/mails",
                        headers=headers,
                        params={"limit": 10, "offset": 0},
                        timeout=aiohttp.ClientTimeout(total=10)
                    ) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            results = data.get("results", [])
                            if results:
                                raw = results[0].get("raw", "")
                                for pattern in patterns:
                                    match = re.search(pattern, raw)
                                    if match:
                                        return match.group(1)
                    
                    logger.info(f"   ⏳ 等待验证码... ({i+1}/{max_tries})")
                    await asyncio.sleep(3)
                except Exception:
                    await asyncio.sleep(3)
        
        raise VerificationCodeTimeout("验证码获取超时")


# ============ 浏览器操作步骤 ============
class BrowserSteps:
    """浏览器注册步骤"""
    
    # 元素选择器（集中管理）
    SELECTORS = {
        'email_input': 'input[type=email]',
        'password_input': 'input[type=password]',
        'submit_button': 'button[type=submit]',
        'code_input': 'input[name="code"]',
        'name_input': 'input[name="name"]',
    }
    
    def __init__(self, page):
        self.page = page
    
    async def click_signup(self) -> bool:
        """点击注册按钮"""
        signup_btn = await self.page.find('免费注册', best_match=True)
        if not signup_btn:
            signup_btn = await self.page.find('Sign up', best_match=True)
        
        if signup_btn:
            await signup_btn.click()
            await asyncio.sleep(2)
            return True
        
        raise BrowserStepError("click_signup", "找不到注册按钮")
    
    async def enter_email(self, email: str) -> bool:
        """输入邮箱"""
        email_input = await self.page.select(self.SELECTORS['email_input'])
        if email_input:
            await email_input.send_keys(email)
            await asyncio.sleep(0.5)
            await self._click_submit()
            await asyncio.sleep(2)
            return True
        
        raise BrowserStepError("enter_email", "找不到邮箱输入框")
    
    async def enter_password(self, password: str) -> bool:
        """输入密码"""
        await asyncio.sleep(1)
        password_input = await self.page.select(self.SELECTORS['password_input'])
        if password_input:
            await password_input.send_keys(password)
            await asyncio.sleep(0.5)
            await self._click_submit()
            await asyncio.sleep(2)
            return True
        
        raise BrowserStepError("enter_password", "找不到密码输入框")
    
    async def enter_verification_code(self, code: str) -> bool:
        """输入验证码"""
        code_input = await self.page.select(self.SELECTORS['code_input'])
        
        if code_input:
            await code_input.send_keys(code)
        else:
            # 可能是多个输入框
            inputs = await self.page.select_all('input')
            entered = False
            for inp in inputs:
                try:
                    val = await inp.get_attribute('value')
                    if val == '' or val is None:
                        input_type = await inp.get_attribute('type')
                        if input_type in ['text', 'tel', 'number', None]:
                            await inp.send_keys(code)
                            entered = True
                            break
                except:
                    continue
            
            if not entered:
                raise BrowserStepError("enter_verification_code", "找不到验证码输入框")
        
        await asyncio.sleep(1)
        await self._click_submit()
        await asyncio.sleep(2)
        return True
    
    async def fill_personal_info(self, name: str = "GPT User") -> bool:
        """填写个人信息"""
        await asyncio.sleep(1)
        
        name_input = await self.page.select(self.SELECTORS['name_input'])
        if name_input:
            await name_input.send_keys(name)
            await asyncio.sleep(0.5)
        
        # 处理生日选择 - 使用 JavaScript 直接设置值
        # 生日格式：月/日/年，选择一个成年人的生日 (1990-06-15)
        birthday_js = """
        (function() {
            const selects = document.querySelectorAll('select');
            selects.forEach((sel, index) => {
                const options = sel.querySelectorAll('option');
                if (options.length > 1) {
                    // 根据select的位置或name来判断是月、日、年
                    const name = sel.name || sel.id || '';
                    if (name.includes('month') || index === 0) {
                        // 月份：选择6 (June)
                        for (let opt of options) {
                            if (opt.value === '6' || opt.textContent.includes('June') || opt.textContent.includes('6')) {
                                sel.value = opt.value;
                                sel.dispatchEvent(new Event('change', { bubbles: true }));
                                break;
                            }
                        }
                    } else if (name.includes('day') || index === 1) {
                        // 日期：选择15
                        for (let opt of options) {
                            if (opt.value === '15' || opt.textContent === '15') {
                                sel.value = opt.value;
                                sel.dispatchEvent(new Event('change', { bubbles: true }));
                                break;
                            }
                        }
                    } else if (name.includes('year') || index === 2) {
                        // 年份：选择1990
                        for (let opt of options) {
                            if (opt.value === '1990' || opt.textContent === '1990') {
                                sel.value = opt.value;
                                sel.dispatchEvent(new Event('change', { bubbles: true }));
                                break;
                            }
                        }
                    }
                    // 如果上面都没匹配到，选择一个非空的中间选项
                    if (!sel.value || sel.value === '') {
                        const midIndex = Math.min(5, Math.floor(options.length / 2));
                        if (options[midIndex] && options[midIndex].value) {
                            sel.value = options[midIndex].value;
                            sel.dispatchEvent(new Event('change', { bubbles: true }));
                        }
                    }
                }
            });
            return 'done';
        })();
        """
        
        try:
            await self.page.evaluate(birthday_js)
            logger.info("   📅 已填写生日")
        except Exception as e:
            logger.warning(f"   ⚠️ 生日选择可能未成功: {e}")
        
        await asyncio.sleep(1)
        await self._click_submit()
        await asyncio.sleep(3)
        return True
    
    async def _click_submit(self) -> bool:
        """点击提交按钮"""
        btn = await self.page.select(self.SELECTORS['submit_button'])
        if btn:
            await btn.click()
            return True
        return False


# ============ 工具函数 ============
def generate_password(length: int = 16) -> str:
    """生成强密码"""
    chars = string.ascii_letters + string.digits + "@#$%"
    password = (
        random.choice(string.ascii_uppercase) +
        random.choice(string.ascii_lowercase) +
        random.choice(string.digits) +
        random.choice("@#$%") +
        ''.join(random.choices(chars, k=length - 4))
    )
    return ''.join(random.sample(password, len(password)))


def save_account(filepath: str, email: str, password: str, status: str = "success"):
    """保存账号到CSV"""
    file_exists = os.path.exists(filepath)
    
    with open(filepath, 'a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(['时间', '邮箱', '密码', '状态'])
        writer.writerow([datetime.now().strftime('%Y-%m-%d %H:%M:%S'), email, password, status])


# ============ 注册编排器 ============
class RegistrationOrchestrator:
    """注册流程编排"""
    
    def __init__(self, config: Config):
        self.config = config
        self.email_service = TempEmailService(config)
    
    async def register_single(self, account_num: int, total: int) -> RegistrationResult:
        """注册单个账号"""
        result = RegistrationResult()
        start_time = time.time()
        
        logger.info(f"\n{'='*50}")
        logger.info(f"   账号 {account_num}/{total}")
        logger.info(f"{'='*50}")
        
        browser = None
        
        try:
            # 1. 创建邮箱
            logger.info("📧 步骤1: 创建临时邮箱...")
            email_data = await self.email_service.create_email()
            email = email_data["address"]
            jwt_token = email_data["jwt"]
            password = generate_password()
            
            result.email = email
            result.password = password
            
            logger.info(f"   ✅ 邮箱: {email}")
            logger.info(f"   🔑 密码: {password}")
            
            # 2. 启动浏览器
            logger.info("🚀 步骤2: 启动浏览器...")
            browser = await uc.start(
                headless=self.config.headless,
                browser_args=[
                    '--disable-blink-features=AutomationControlled',
                    '--no-first-run',
                    '--no-default-browser-check'
                ]
            )
            
            page = await browser.get('https://chatgpt.com/auth/login')
            await asyncio.sleep(2)
            logger.info("   ✅ 页面加载完成")
            
            steps = BrowserSteps(page)
            
            # 3. 点击注册
            logger.info("📝 步骤3: 点击免费注册...")
            await steps.click_signup()
            logger.info("   ✅ 已点击")
            
            # 4. 输入邮箱
            logger.info("📧 步骤4: 输入邮箱...")
            await steps.enter_email(email)
            logger.info("   ✅ 已提交")
            
            # 5. 输入密码
            logger.info("🔒 步骤5: 输入密码...")
            await steps.enter_password(password)
            logger.info("   ✅ 已提交")
            
            # 6. 获取验证码
            logger.info("📬 步骤6: 获取验证码...")
            await asyncio.sleep(2)
            code = await self.email_service.get_verification_code(jwt_token)
            logger.info(f"   ✅ 验证码: {code}")
            
            # 7. 输入验证码
            logger.info("✔️ 步骤7: 输入验证码...")
            await steps.enter_verification_code(code)
            logger.info("   ✅ 已提交")
            
            # 8. 填写个人信息
            logger.info("👤 步骤8: 填写个人信息...")
            await steps.fill_personal_info()
            logger.info("   ✅ 已提交")
            
            # 成功
            result.success = True
            result.elapsed_time = time.time() - start_time
            
            logger.info(f"\n   🎉 注册成功！耗时: {result.elapsed_time:.1f}秒")
            save_account(self.config.output_file, email, password, "success")
            
            await asyncio.sleep(2)
            
        except RegistrationError as e:
            result.error = str(e)
            result.failed_step = getattr(e, 'step', None)
            logger.error(f"   ❌ {e}")
            if result.email:
                save_account(self.config.output_file, result.email, result.password, f"failed: {e}")
                
        except Exception as e:
            result.error = str(e)
            logger.error(f"   ❌ 异常: {e}")
            if result.email:
                save_account(self.config.output_file, result.email, result.password, f"failed: {e}")
        
        finally:
            if browser:
                try:
                    browser.stop()
                except:
                    pass
        
        return result
    
    async def register_with_retry(self, account_num: int, total: int) -> RegistrationResult:
        """带重试的注册"""
        for retry in range(self.config.max_retries):
            if retry > 0:
                logger.info(f"\n⏳ 第 {retry + 1} 次重试...")
                await asyncio.sleep(self.config.retry_delay)
            
            result = await self.register_single(account_num, total)
            
            if result.success:
                return result
        
        return result
    
    async def register_batch(self) -> List[RegistrationResult]:
        """批量注册"""
        total = self.config.batch_count
        
        logger.info("\n" + "="*60)
        logger.info(f"   ChatGPT 批量注册 (重构版)")
        logger.info(f"   计划注册: {total} 个账号")
        logger.info(f"   模式: {'无头' if self.config.headless else '有头'}")
        logger.info("="*60)
        
        start_time = time.time()
        results = []
        
        for i in range(1, total + 1):
            result = await self.register_with_retry(i, total)
            results.append(result)
            
            if i < total:
                delay = random.uniform(5, 10)
                logger.info(f"\n⏳ 等待 {delay:.1f} 秒后注册下一个...")
                await asyncio.sleep(delay)
        
        # 汇总
        elapsed = time.time() - start_time
        success_count = sum(1 for r in results if r.success)
        
        logger.info("\n" + "="*60)
        logger.info("   📊 批量注册完成!")
        logger.info("="*60)
        logger.info(f"   ✅ 成功: {success_count}")
        logger.info(f"   ❌ 失败: {total - success_count}")
        logger.info(f"   ⏱️ 总耗时: {elapsed:.1f}秒")
        logger.info(f"   📄 结果保存: {self.config.output_file}")
        logger.info("="*60)
        
        # 显示成功账号
        logger.info("\n成功账号列表:")
        for r in results:
            if r.success:
                logger.info(f"   📧 {r.email} | 🔑 {r.password}")
        
        return results


# ============ 命令行入口 ============
def main():
    import argparse
    
    parser = argparse.ArgumentParser(description='ChatGPT 批量注册 (重构版)')
    parser.add_argument('-n', '--count', type=int, help='注册数量')
    parser.add_argument('--headless', action='store_true', help='启用无头模式')
    parser.add_argument('--retries', type=int, help='最大重试次数')
    
    args = parser.parse_args()
    
    # 加载配置
    config = Config()
    
    # 命令行参数覆盖
    if args.count:
        config.batch_count = args.count
    if args.headless:
        config.headless = True
    if args.retries:
        config.max_retries = args.retries
    
    # 验证配置
    if not config.validate():
        logger.error("\n⚠️ 请先配置 .env 文件，参考 .env.example")
        sys.exit(1)
    
    # 运行
    orchestrator = RegistrationOrchestrator(config)
    asyncio.run(orchestrator.register_batch())


if __name__ == "__main__":
    main()
