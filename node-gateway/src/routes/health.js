/**
 * Health check route for API Gateway and upstream AI microservice.
 */
const express = require('express');
const axios = require('axios');
const config = require('../config');

const router = express.Router();

router.get('/', (req, res) => {
  res.json({
    status: 'ok',
    service: 'SmartPlot AI Gateway',
    version: '1.0.0',
    health: '/health',
    endpoints: [
      '/health',
      '/api/v1/plans/generate',
      '/api/v1/plans/generate-async',
      '/api/v1/plans/status/:jobId',
      '/api/v1/plans/validate-edit',
      '/api/v1/plans/apply-edit',
    ],
  });
});

router.get('/health', async (req, res) => {
  let aiServiceStatus = 'unknown';
  let aiServiceLatencyMs = null;

  try {
    const startTime = Date.now();
    const response = await axios.get(`${config.aiServiceUrl}/health`, {
      timeout: 3000,
    });
    aiServiceLatencyMs = Date.now() - startTime;
    aiServiceStatus = response.data.status === 'ok' ? 'healthy' : 'degraded';
  } catch (err) {
    aiServiceStatus = 'unreachable';
  }

  res.json({
    status: 'ok',
    ready: aiServiceStatus === 'healthy',
    gateway: {
      name: 'smartplot-gateway',
      version: '1.0.0',
      uptime_seconds: Math.floor(process.uptime()),
    },
    ai_microservice: {
      url: config.aiServiceUrl,
      status: aiServiceStatus,
      latency_ms: aiServiceLatencyMs,
    },
  });
});

module.exports = router;
