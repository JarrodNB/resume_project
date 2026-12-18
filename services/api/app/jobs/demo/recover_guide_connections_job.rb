# Ends demo guide rooms whose agent went quiet, about once a minute (config/recurring.yml).
# See Demo::RecoverGuideConnectionsService; safe to run twice or alongside a late agent call.
module Demo
  class RecoverGuideConnectionsJob < ApplicationJob
    queue_as :maintenance

    def perform
      RecoverGuideConnectionsService.call
    end
  end
end
