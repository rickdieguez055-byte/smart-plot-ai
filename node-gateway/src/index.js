/**
 * SmartPlot API Gateway Entrypoint
 */
const express = require('express');
const cors = require('cors');
const helmet = require('helmet');
const morgan = require('morgan');
const config = require('./config');
const healthRoutes = require('./routes/health');
const plansRoutes = require('./routes/plans');
const errorHandler = require('./middleware/errorHandler');
const createRateLimiter = require('./middleware/rateLimiter');

const app = express();
app.set('trust proxy', 1);

// Security and utility middleware
app.use(helmet({ crossOriginResourcePolicy: false }));
app.use(cors({ origin: config.corsOrigin }));
app.use(morgan(config.nodeEnv === 'development' ? 'dev' : 'combined'));
app.use(express.json({ limit: '10mb' }));

// Public API rate limiting (protects CP-SAT/ML compute endpoints against abuse)
const plansRateLimiter = createRateLimiter({
  windowMs: parseInt(process.env.RATE_LIMIT_WINDOW_MS, 10) || 60000,
  maxRequests: parseInt(process.env.RATE_LIMIT_MAX, 10) || 60,
});

// Route Mounts
app.use('/', healthRoutes);
app.use('/api/v1/plans', plansRateLimiter, plansRoutes);

// Catch-all 404
app.use((req, res) => {
  res.status(404).json({
    status: 'error',
    code: 'ROUTE_NOT_FOUND',
    message: `Resource not found on path: ${req.originalUrl}`,
  });
});

// Error handling middleware
app.use(errorHandler);

if (require.main === module) {
  const server = app.listen(config.port, config.host, () => {
    console.log(`[SmartPlot Gateway] Server running on http://${config.host}:${config.port} (${config.nodeEnv})`);
    console.log(`[SmartPlot Gateway] Upstream AI Microservice: ${config.aiServiceUrl}`);
  });
  server.keepAliveTimeout = 65000;
  server.headersTimeout = 66000;
}

module.exports = app;
