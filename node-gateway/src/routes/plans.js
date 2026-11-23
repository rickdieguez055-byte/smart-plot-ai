/**
 * AI Layout Generation Routes per SP-AI-05, SP-AI-06, SP-AI-11, SP-AI-13.
 */
const express = require('express');
const axios = require('axios');
const config = require('../config');
const authMiddleware = require('../middleware/auth');
const { validatePlanGenerateRequest, validatePlanEditRequest } = require('../middleware/validator');

const router = express.Router();

/**
 * POST /api/v1/plans/generate
 * Gateway proxy to Python/FastAPI AI Microservice (Synchronous)
 */
router.post(
  '/generate',
  authMiddleware,
  validatePlanGenerateRequest,
  async (req, res, next) => {
    try {
      const response = await axios.post(
        `${config.aiServiceUrl}/api/v1/plans/generate`,
        req.body,
        {
          timeout: config.aiServiceTimeoutMs,
          headers: {
            'Content-Type': 'application/json',
            'X-Gateway-User-Id': req.user ? req.user.id : 'anonymous',
            'X-Gateway-User-Role': req.user ? req.user.role : 'Buyer/Client',
            'X-Internal-Key': config.internalApiKey,
          },
        }
      );

      return res.status(response.status).json(response.data);
    } catch (err) {
      return next(err);
    }
  }
);

/**
 * POST /api/v1/plans/generate-async
 * Submits background layout generation job
 */
router.post(
  '/generate-async',
  authMiddleware,
  validatePlanGenerateRequest,
  async (req, res, next) => {
    try {
      const response = await axios.post(
        `${config.aiServiceUrl}/api/v1/plans/generate-async`,
        req.body,
        {
          timeout: 10000,
          headers: {
            'Content-Type': 'application/json',
            'X-Gateway-User-Id': req.user ? req.user.id : 'anonymous',
            'X-Gateway-User-Role': req.user ? req.user.role : 'Buyer/Client',
            'X-Internal-Key': config.internalApiKey,
          },
        }
      );

      return res.status(response.status).json(response.data);
    } catch (err) {
      return next(err);
    }
  }
);

/**
 * GET /api/v1/plans/status/:jobId
 * Polls background generation job status
 */
router.get(
  '/status/:jobId',
  authMiddleware,
  async (req, res, next) => {
    try {
      const response = await axios.get(
        `${config.aiServiceUrl}/api/v1/plans/status/${req.params.jobId}`,
        {
          timeout: 5000,
          headers: {
            'X-Internal-Key': config.internalApiKey,
          },
        }
      );

      return res.status(response.status).json(response.data);
    } catch (err) {
      return next(err);
    }
  }
);

/**
 * POST /api/v1/plans/validate-edit
 * Validates user-edited room geometry
 */
router.post(
  '/validate-edit',
  authMiddleware,
  validatePlanEditRequest,
  async (req, res, next) => {
    try {
      const response = await axios.post(
        `${config.aiServiceUrl}/api/v1/plans/validate-edit`,
        req.body,
        {
          timeout: config.aiServiceTimeoutMs,
          headers: {
            'Content-Type': 'application/json',
            'X-Gateway-User-Id': req.user ? req.user.id : 'anonymous',
            'X-Gateway-User-Role': req.user ? req.user.role : 'Buyer/Client',
            'X-Internal-Key': config.internalApiKey,
          },
        }
      );

      return res.status(response.status).json(response.data);
    } catch (err) {
      return next(err);
    }
  }
);

/**
 * POST /api/v1/plans/apply-edit
 * Validates and applies user-edited room geometry, regenerating layout
 */
router.post(
  '/apply-edit',
  authMiddleware,
  validatePlanEditRequest,
  async (req, res, next) => {
    try {
      const response = await axios.post(
        `${config.aiServiceUrl}/api/v1/plans/apply-edit`,
        req.body,
        {
          timeout: config.aiServiceTimeoutMs,
          headers: {
            'Content-Type': 'application/json',
            'X-Gateway-User-Id': req.user ? req.user.id : 'anonymous',
            'X-Gateway-User-Role': req.user ? req.user.role : 'Buyer/Client',
            'X-Internal-Key': config.internalApiKey,
          },
        }
      );

      return res.status(response.status).json(response.data);
    } catch (err) {
      return next(err);
    }
  }
);

module.exports = router;
