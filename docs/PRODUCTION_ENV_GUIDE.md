# IndianMatter — Production Environment Variables Guide

> **Security:** Never commit real secrets to Git. Your ready-to-copy file (with real values copied directly from your local `.env` files and fresh `SECRET_KEY`/`SESSION_SECRET`) is saved **outside all Git repos** at:
> `C:\Users\saisu\indianmatter_datasets\PRODUCTION_ENV_READY.env`

## 1. Database & Security (Main API)
| Variable | Purpose | Production Value |
| :--- | :--- | :--- |
| `MONGO_URL` | MongoDB Atlas connection string (`IndianMaterialsAI`) | `mongodb+srv://...` (from Atlas) |
| `MONGO_DB_NAME` | Primary database name | `IndianMaterialsAI` |
| `MONGO_ACCOUNT_DB_NAME` | User accounts database name | `IndianMaterialsAI` |
| `MONGO_SERVER_SELECTION_TIMEOUT_MS` | Atlas cold-connect timeout | `10000` |
| `SECRET_KEY` | JWT signing key (must stay constant across restarts) | 64-char random hex |
| `SESSION_SECRET` | Starlette OAuth state signing key | 64-char random hex |
| `PRODUCTION` | Disables `/docs`, `/redoc`, `/openapi.json` | `1` |

## 2. Google / GitHub OAuth & CORS
| Variable | Purpose | Production Value |
| :--- | :--- | :--- |
| `GOOGLE_CLIENT_ID` | Google OAuth 2.0 Client ID | From Google Cloud Console |
| `GOOGLE_CLIENT_SECRET` | Google OAuth 2.0 Client Secret | From Google Cloud Console |
| `GOOGLE_REDIRECT_URI` | Exact callback URL (must match Google Console) | `https://<api-domain>/api/auth/google/callback` |
| `FRONTEND_URL` | Redirect target after OAuth login | `https://<frontend-domain>` |
| `CORS_ORIGINS` | Allowed browser origins (comma-separated) | `https://<frontend-domain>` |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | Optional GitHub OAuth | Leave empty to hide button |
| `GITHUB_REDIRECT_URI` | Optional GitHub callback | `https://<api-domain>/api/auth/github/callback` |

## 3. SMTP Email (6-Digit OTP + DFT Validation Requests)
| Variable | Purpose | Production Value |
| :--- | :--- | :--- |
| `SMTP_HOST` | SMTP server | `smtp.gmail.com` |
| `SMTP_PORT` | SMTP TLS port | `587` |
| `SMTP_USERNAME` | SMTP login account | Your sender email |
| `SMTP_PASSWORD` | SMTP app password (**rotate before prod**) | Gmail App Password |
| `SMTP_FROM_EMAIL` | Visible `From` address | Your sender email |
| `SMTP_USE_TLS` | Enable STARTTLS | `true` |
| `DFT_REQUEST_EMAIL` | Inbox receiving DFT requests + `.cif` attachments | Team inbox (defaults to `SMTP_FROM_EMAIL`) |

## 4. Materials APIs & ML Models (Inference GPU Server)
| Variable | Purpose | Production Value |
| :--- | :--- | :--- |
| `MP_API_KEY` | Materials Project API (**rotate before prod**) | New key from Materials Project |
| `HF_TOKEN` / `HUGGINGFACE_HUB_TOKEN` | Hugging Face download token | Read token |
| `HF_MODEL_REPO_ID` | Pretrained model repository | `SaiSubodh/indianmatter-models` |
| `MACE_MODEL` / `MACE_DEVICE` | MACE relaxer model & device | `medium` / `cuda` |
| `CRYSTALLM_CHECKPOINT_PATH` | Path to CrystaLLM checkpoint | Path inside container |
| `INDIANMATTER_DATASETS_ROOT` | Local `<db>/family/<family_name>/` CIF store | `/data/indianmatter_datasets` |
| `INFERENCE_BASE_URL` | GPU inference API base URL | `http://<gpu-host>:5000` |

## 5. Frontend Build Variables (Vercel / Cloudflare Pages)
| Variable | Purpose | Production Value |
| :--- | :--- | :--- |
| `VITE_API_BASE_URL` | Main API base URL | `https://<api-domain>` |
| `VITE_TOPATH_URL` | API base URL alias | `https://<api-domain>` |
| `VITE_SUPABASE_URL` | OpenAlex/Supabase literature finder URL | From Supabase project |
| `VITE_SUPABASE_ANON_KEY` | Supabase public anon key | From Supabase project |

## Pre-Launch Checklist
1. Rotate **`MP_API_KEY`** and **`SMTP_PASSWORD`**.
2. Replace the `# UPDATE FOR PROD:` lines in `PRODUCTION_ENV_READY.env` with your real HTTPS domains.
3. Add `https://<api-domain>/api/auth/google/callback` in Google Cloud Console → Authorized redirect URIs.
4. Keep `mp_cache/` mounted persistently on the GPU server.
