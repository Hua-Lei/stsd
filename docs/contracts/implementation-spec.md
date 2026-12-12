# 实现声明

一条修订至多有一个实现。实现不是一段代码文本，而是一份声明：它说明这份实现跑在哪个平台、由哪些文件构成、需要什么环境、以及执行时需要被填入什么。

当前只有 pytest 一个平台。声明在代码里是「抽象基类 + 平台自校验数据类」：`Implementation` 抽象基类承载通用字段 `kind`、`source`、`inputs`，平台子类声明 `kind` 即自动注册并自己校验平台字段，不再拆成通用的形状对象。

## 构成

`Implementation` 由以下部分组成：

*   `kind` 平台标识，当前只接受 `pytest`
*   `source` 文件包
*   `inputs` 执行时需要被填入的绑定名，只有名字，没有值
*   平台字段，形状随 `kind` 而定

`Package` 是这份实现的文件集合，每个 `File` 是包内路径加内容哈希。文件内容不在声明里，取法见用例库的 `get_implementation_files`。

写入时（`SetImplementation`）随声明一起提交包内路径到内容的映射，用例库按内容计算并校验哈希；落库的声明只保存路径与哈希。读取时 `get_implementation_files` 按哈希取回内容，声明与内容分离不影响调用方拿到的文件集合。

实现挂在修订上，不是挂在测试点上，它的标识是 `(testpoint_id, revision_ver)`。

`docs/contracts/` 里的实现声明由 `stsd.shared.implementation` 提供，平台用 `parse_implementation` 按 `kind` 解析。

## inputs

`inputs` 是执行时绑定名的声明：非空、无重复，每项是合法的变量名（`^[A-Za-z][A-Za-z0-9_]*$`）。pytest 平台默认为 `("base_url",)`，实现可以按需声明更多绑定。

执行器把绑定作为环境变量传入容器：绑定名转成大写、非字母数字换成 `_`、加 `STSD_` 前缀，`base_url` 对应 `STSD_BASE_URL`。实现从环境变量取得绑定值，不要把值写进文件。

### 平台内置绑定

执行器每次执行都会自动附加两个内置绑定，不需要在 `inputs` 里声明：

*   `run_id`：本次执行的标识。任务执行取队列行的 `task_run_id`，单条试跑取 `trial-` 加 12 位十六进制
*   `test_prefix`：由 `run_id` 去除非字母数字字符、转小写后取前 8 位，加 `stsd_` 前缀，例如 `stsd_8f3a1c2d`

两者映射为 `STSD_RUN_ID` 与 `STSD_TEST_PREFIX`。项目 `web_config` 里的同名字段不能覆盖它们；用例用这个前缀拼出本次执行独有的数据标识，避免回归重跑时的唯一键冲突。

## pytest

pytest 平台的字段是 `python_version`、`pip`、`main_file`：

*   `python_version` 是构建环境的 Python 版本，形如 `3.14` 或 `3.14.10`
*   `pip` 是 pip 依赖行，每行一个包，不能以 `-` 开头
*   `main_file` 是入口文件，必须是 `source` 里存在的一个路径

## 声明与绑定

实现**声明**它需要哪些绑定，这部分跟着修订冻结，不可变。执行器执行时取值**绑定**，同一条修订换一个环境重跑，变的只是绑定。

## 序列化形状

落库与 HTTP 返回保持历史形状：平台字段放在 `requirements` 与 `runtime_spec` 两个对象里。解析时同时接受历史形状、平台字段平铺在顶层的形状，以及平台字段收在 `spec` 对象里的形状，已有库记录与前端编辑器因此不需要跟着改。

## 加一个平台

继承 `Implementation` 并声明 `kind` 即自动注册，`parse_implementation` 按 `kind` 取到子类，不需要改任何解析分支。要同时动两处：这份契约里的形状、`stsd.shared.implementation` 里的平台数据类与执行器里对应的平台适配器。两处都动完才算支持。
