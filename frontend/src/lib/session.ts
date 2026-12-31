const key = "accessToken";

export function getAccessToken() {
  return sessionStorage.getItem(key) || localStorage.getItem(key);
}

export function saveAccessToken(token: string | null, remember = true) {
  sessionStorage.removeItem(key);
  localStorage.removeItem(key);
  localStorage.removeItem("userProfile");
  if (token) {
    const storage = remember ? localStorage : sessionStorage;
    storage.setItem(key, token);
  }
}
