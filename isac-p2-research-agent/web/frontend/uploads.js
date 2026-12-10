export function readUpload(file, limit = 12) {
  if (file.size > limit * 1024 * 1024) throw Error('每份资料限 ' + limit + ' MB')
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(Error('读取文件失败'))
    reader.readAsDataURL(file)
  })
}
