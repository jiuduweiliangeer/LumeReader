"""Readable outcomes: transfer errors precede optional typography notices."""
def result_details(result):
    sent=result.get('device_path','')
    error=result.get('send_error','')
    if error:
        status=('发送失败。原文件已保留，可直接重新发送。' if result.get('operation')=='send'
                else '转换完成，发送失败。转换文件已保留，可直接重新发送。')
    elif sent:
        status='已发送到 Kindle。'
    else:
        status='转换完成。'
    parts=[status]
    if error: parts.append('发送失败原因：\n'+error)
    parts.append('文件：'+result['output'])
    if sent: parts.append('Kindle 位置：'+sent)
    transfer=result.get('transfer_warnings',[])
    if transfer: parts.append('传输附加提示（书籍已发送）：\n'+'\n'.join(transfer))
    notices=[m.replace('KFX 采用独立开源编码器；','') for m in result.get('warnings',[])
             if not m.startswith('Kindle 阅读设置可以覆盖书内字体')]
    if notices: parts.append('转换提示（不影响发送）：\n'+'\n'.join(notices))
    return '\n\n'.join(parts)
