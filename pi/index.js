import { fileURLToPath } from 'node:url'

// Pi connects these tools; its selected model and existing authentication stay in Pi.
export default function live2dRigger(pi) {
  pi.registerMcpServer('live2d-rigger', {
    command: process.env.LIVE2D_PYTHON || 'python3',
    args: [fileURLToPath(new URL('../server.py', import.meta.url))],
  })
}
