Feature: CV upload

  Scenario: A valid CV returns five matches
    Given the upload page is open
    When the user uploads a CV that produces five matches
    Then five match cards are displayed

  Scenario: A valid CV returns no matches
    Given the upload page is open
    When the user uploads a CV that produces no matches
    Then the no matches card is displayed

  Scenario: After a rejected file the user can try again
    Given the upload page is open
    When the user uploads a rejected file
    Then the page allows for a retry in the upload
