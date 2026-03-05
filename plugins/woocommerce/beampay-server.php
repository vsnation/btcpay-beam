<?php
/**
 * Plugin Name: BeamPayServer for WooCommerce
 * Description: Accept BEAM Privacy payments via BeamPayServer (BTCPay-compatible)
 * Version: 1.0.0
 * Author: BEAM Privacy
 * Requires at least: 5.0
 * Requires PHP: 7.4
 *
 * Drop-in replacement for BTCPay Server WooCommerce plugin.
 * Merchants who already run BTCPay can just change the server URL.
 */

if (!defined('ABSPATH')) exit;

add_action('plugins_loaded', 'beampay_server_init');

function beampay_server_init() {
    if (!class_exists('WC_Payment_Gateway')) return;

    class WC_Gateway_BeamPayServer extends WC_Payment_Gateway {
        public function __construct() {
            $this->id = 'beampayserver';
            $this->icon = '';
            $this->has_fields = false;
            $this->method_title = 'BEAM Privacy (BeamPayServer)';
            $this->method_description = 'Accept BEAM payments via BeamPayServer - BTCPay-compatible';
            $this->supports = array('products');

            $this->init_form_fields();
            $this->init_settings();

            $this->title = $this->get_option('title');
            $this->description = $this->get_option('description');
            $this->server_url = rtrim($this->get_option('server_url'), '/');
            $this->api_key = $this->get_option('api_key');
            $this->store_id = $this->get_option('store_id');
            $this->webhook_secret = $this->get_option('webhook_secret');

            add_action('woocommerce_update_options_payment_gateways_' . $this->id, array($this, 'process_admin_options'));
            add_action('woocommerce_api_beampayserver', array($this, 'handle_webhook'));
        }

        public function init_form_fields() {
            $this->form_fields = array(
                'enabled' => array(
                    'title' => 'Enable/Disable',
                    'type' => 'checkbox',
                    'label' => 'Enable BEAM payments',
                    'default' => 'no',
                ),
                'title' => array(
                    'title' => 'Title',
                    'type' => 'text',
                    'default' => 'BEAM Privacy',
                    'desc_tip' => true,
                    'description' => 'Payment method title shown at checkout.',
                ),
                'description' => array(
                    'title' => 'Description',
                    'type' => 'textarea',
                    'default' => 'Pay with BEAM - private cryptocurrency',
                ),
                'server_url' => array(
                    'title' => 'BeamPayServer URL',
                    'type' => 'text',
                    'description' => 'Your BeamPayServer instance URL (e.g., https://pay.yourstore.com)',
                    'default' => 'http://127.0.0.1:8420',
                ),
                'api_key' => array(
                    'title' => 'API Key',
                    'type' => 'password',
                    'description' => 'API key from BeamPayServer',
                ),
                'store_id' => array(
                    'title' => 'Store ID',
                    'type' => 'text',
                    'description' => 'Store ID from BeamPayServer',
                ),
                'webhook_secret' => array(
                    'title' => 'Webhook Secret',
                    'type' => 'password',
                    'description' => 'Webhook secret for verifying callbacks',
                ),
            );
        }

        public function process_payment($order_id) {
            $order = wc_get_order($order_id);

            // Create invoice via BeamPayServer API (BTCPay Greenfield compatible)
            $response = wp_remote_post($this->server_url . '/api/v1/stores/' . $this->store_id . '/invoices', array(
                'headers' => array(
                    'Authorization' => 'token ' . $this->api_key,
                    'Content-Type' => 'application/json',
                ),
                'body' => json_encode(array(
                    'amount' => floatval($order->get_total()),
                    'currency' => $order->get_currency() === 'BEAM' ? 'BEAM' : 'BEAM',
                    'orderId' => strval($order_id),
                    'itemDesc' => 'Order #' . $order_id,
                    'metadata' => array(
                        'orderId' => $order_id,
                        'buyerEmail' => $order->get_billing_email(),
                    ),
                    'checkout' => array(
                        'redirectUrl' => $this->get_return_url($order),
                    ),
                    'notificationUrl' => WC()->api_request_url('beampayserver'),
                )),
                'timeout' => 30,
            ));

            if (is_wp_error($response)) {
                wc_add_notice('Payment error: Could not connect to payment server.', 'error');
                return;
            }

            $body = json_decode(wp_remote_retrieve_body($response), true);

            if (empty($body['id'])) {
                wc_add_notice('Payment error: Invalid response from payment server.', 'error');
                return;
            }

            // Store invoice ID in order meta
            $order->update_meta_data('_beampay_invoice_id', $body['id']);
            $order->save();

            // Mark as pending
            $order->update_status('pending', 'Awaiting BEAM payment');

            // Empty cart
            WC()->cart->empty_cart();

            // Redirect to BeamPayServer checkout page
            return array(
                'result' => 'success',
                'redirect' => $body['checkoutLink'],
            );
        }

        public function handle_webhook() {
            $payload = file_get_contents('php://input');
            $data = json_decode($payload, true);

            if (empty($data)) {
                status_header(400);
                exit;
            }

            // Verify signature if secret is set
            if ($this->webhook_secret) {
                $sig_header = isset($_SERVER['HTTP_BTCPAY_SIG']) ? $_SERVER['HTTP_BTCPAY_SIG'] : '';
                $expected = 'sha256=' . hash_hmac('sha256', $payload, $this->webhook_secret);
                if (!hash_equals($expected, $sig_header)) {
                    status_header(403);
                    exit;
                }
            }

            $invoice_id = isset($data['invoiceId']) ? $data['invoiceId'] : '';
            $event_type = isset($data['type']) ? $data['type'] : '';
            $order_id = isset($data['orderId']) ? $data['orderId'] : '';

            if (!$order_id && $invoice_id) {
                // Look up order by invoice ID
                $orders = wc_get_orders(array(
                    'meta_key' => '_beampay_invoice_id',
                    'meta_value' => $invoice_id,
                    'limit' => 1,
                ));
                if (!empty($orders)) {
                    $order_id = $orders[0]->get_id();
                }
            }

            if (!$order_id) {
                status_header(200);
                exit;
            }

            $order = wc_get_order($order_id);
            if (!$order) {
                status_header(200);
                exit;
            }

            switch ($event_type) {
                case 'InvoiceReceivedPayment':
                case 'InvoiceProcessing':
                    $order->update_status('on-hold', 'BEAM payment received, awaiting confirmation');
                    break;
                case 'InvoiceSettled':
                case 'InvoicePaymentSettled':
                    $order->payment_complete($invoice_id);
                    $order->add_order_note('BEAM payment confirmed via BeamPayServer');
                    break;
                case 'InvoiceExpired':
                    $order->update_status('cancelled', 'BEAM payment expired');
                    break;
                case 'InvoiceInvalid':
                    $order->update_status('failed', 'BEAM payment invalid');
                    break;
            }

            status_header(200);
            exit;
        }
    }

    add_filter('woocommerce_payment_gateways', function($gateways) {
        $gateways[] = 'WC_Gateway_BeamPayServer';
        return $gateways;
    });
}
