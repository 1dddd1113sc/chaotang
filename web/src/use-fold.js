import { ref, toValue, watch } from 'vue'

// 只保存本机的界面偏好。浏览器禁用本地存储时，本次操作仍然生效。
export function useFold(key, reveal = false) {
  const expanded = ref(true)
  const storageKey = () => 'yzg2.fold.' + toValue(key)
  watch(storageKey, name => {
    expanded.value = true
    try { expanded.value = localStorage.getItem(name) !== 'closed' } catch {}
    if (toValue(reveal)) expanded.value = true
  }, { immediate: true })
  watch(() => toValue(reveal), target => {
    if (target) expanded.value = true
  })
  function toggle() {
    expanded.value = !expanded.value
    try {
      if (expanded.value) localStorage.removeItem(storageKey())
      else localStorage.setItem(storageKey(), 'closed')
    } catch {}
  }
  return { expanded, toggle }
}
