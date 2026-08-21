import { ApiError } from './api/client'


/** Map a raised error to a human-readable surface message. */
export function messageFromError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 409) return '正文版本已经变化，请刷新后重新操作。'
    if (error.status === 404) return '目标内容不存在或已被移除。'
    return `本地服务请求失败（${error.status}）`
  }
  if (error instanceof TypeError) return '无法连接本地创作服务，请确认 API 已启动。'
  return error instanceof Error ? error.message : '发生了未知错误。'
}