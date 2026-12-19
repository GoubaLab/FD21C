# CONTROL updater protocol v1 (FD21C RevC4.6)

协议设计记录。模拟验证不代表实板验收。首次用 TARGET ROM ISP 写入完整安装镜像，随后仅接 CONTROL 到电脑即可升级。CONTROL 的 CH341/USART3 为115200 8N1，无主机RTS/CTS，利用板载RDY#/TEN#。网页使用 Web Serial；先开端口，再 DTR=true 保持100ms，DTR=false，让复位电路产生脉冲。若驱动不支持DTR，网页提示手动RESET（不要按BOOT）。BOOT会进入厂家ROM，不能进入本升级器。

Flash：boot 0x08000000..0x08003fff（16KiB）；应用 0x08004000..0x0801efff（108KiB）；元数据 0x0801f000..0x0801ffff（4KiB）。应用链接到物理0x08004000，boot链接0。升级器不能擦写自身，不更改option bytes。开机等待有效HELLO约1500ms；超时且应用有效时启动应用。无效应用则持续等待。升级期间停留下载模式；断线/掉电后下次启动仍可CONTROL恢复，未提供旧版自动回滚。

帧复用现有FD v1：46 44 / version=1 / kind=0请求或1响应 / sequence LE16 / command / status / length LE16 / payload / CRC16-CCITT-FALSE LE16（覆盖version到payload）。最大payload256。只允许一问一答，收到ACK再发送下一块；不自动重发擦写命令。响应必须匹配sequence和command，status=0才成功。非0含义沿用FD_INVALID=1, FD_BUSY=2, FD_UNSUPPORTED=3, FD_STATE=4, FD_OVERFLOW=5, FD_CLOCK=6。无效CRC帧不执行任何操作。

所有多字节整数小端。

|命令|请求payload|成功响应payload|
|---|---|---|
|HELLO 0x70|ASCII FDUP + nonce u32|ASCII FDBL + protocol u32=1 + board u32=0xc4063050 + appAddress u32=0x08004000 + capacity u32=0x1b000 + maxChunk u32=248 + appValid u32 0/1 + nonce u32 echo（共32字节）|
|BEGIN 0x71|nonce u32 + board u32 + imageLength u32 + imageCRC32 u32（共16）|nextOffset u32=0|
|WRITE 0x72|nonce u32 + offset u32 + data（1..248，除最后块外偶数字节）|nextOffset u32|
|COMMIT 0x73|nonce u32|imageLength u32 + imageCRC32 u32（共8）|
|RUN 0x74|nonce u32|空（ACK排空后跳转应用）|

HELLO的nonce必须非0，新的HELLO可重置会话并取消当前传输（原有效应用尚未BEGIN则不受影响）。BEGIN校验板ID和容量，再先擦元数据并确认擦空，然后擦全部应用区。只接受从0连续写入；重复、跳块、越界和错nonce拒绝。最后奇数长度用0xff补齐半字但CRC仅覆盖原长度。Flash写失败/Commit CRC失败会使会话失效，需重新HELLO+BEGIN。

CRC32=IEEE reflected poly0xedb88320, initial0xffffffff, xorout0xffffffff。COMMIT必须收齐全部字节，并重新从Flash计算CRC；成功后先写元数据前28字节并核验，再最后写4字节提交标记，最后读回完整元数据。RUN及每次开机均重新校验元数据和应用CRC，禁止启动不完整镜像。CRC用于完整性而非签名认证，只有网页同源发布清单中的SHA-256匹配固件可由默认UI发送。

元数据32字节：magic u32=0x50414446 (FDAP)，format=1，imageLength，imageCRC32，board=0xc4063050，appAddress=0x08004000，headerCRC32（前24字节），commit u32=0x54494d43 (CMIT)。未写区保持0xff。厂家首次安装镜像包含boot、0xff间隙、app、元数据，至0x1f020结束；网页ROM模式原有1KiB补齐不会影响布局。

单线更新BIN只能在appAddress处使用，不能用TARGET ROM从0烧它。首次完整安装BIN不能通过CONTROL写入应用分区。两种清单必须分别锁定角色、地址、长度和SHA-256。v0.8.0 应用沿用 v1 业务协议并支持 UID，新增引导安装布局，不要求应用处理升级命令；DTR复位捕获启动窗口。
